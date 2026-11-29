// 3D 탐험의 노드를 천체로: 군집 중심은 빛나는 항성, 자료 노드는 표면 무늬·명암·대기를 가진 행성.
// 행성은 군집 색을 중심으로 한 줄무늬 가스 행성(색 조합 3가지)이라 유형 구분은 그대로 지킨다.
// 행성은 군집별 InstancedMesh(행성·대기·고리)로 그려 노드 2,000개에서도 그리기 호출이 적다.
import * as THREE from 'three'

/** 3차원 값 노이즈(격자 해시 + 부드러운 보간). 원통 좌표로 뽑아 텍스처 좌우 이음매가 없게 한다 */
function noise3(seed: number) {
  const hash = (x: number, y: number, z: number) => {
    let h = (x * 374761393 + y * 668265263 + z * 1274126177 + seed * 144269) | 0
    h = Math.imul(h ^ (h >>> 13), 1274126177)
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296
  }
  const sm = (t: number) => t * t * (3 - 2 * t)
  const n = (x: number, y: number, z: number) => {
    const xi = Math.floor(x)
    const yi = Math.floor(y)
    const zi = Math.floor(z)
    const xf = sm(x - xi)
    const yf = sm(y - yi)
    const zf = sm(z - zi)
    const l = (a: number, b: number, t: number) => a + (b - a) * t
    const c = (dx: number, dy: number, dz: number) => hash(xi + dx, yi + dy, zi + dz)
    return l(
      l(l(c(0, 0, 0), c(1, 0, 0), xf), l(c(0, 1, 0), c(1, 1, 0), xf), yf),
      l(l(c(0, 0, 1), c(1, 0, 1), xf), l(c(0, 1, 1), c(1, 1, 1), xf), yf),
      zf,
    )
  }
  // 여러 옥타브를 겹친 값(0~1)
  return (x: number, y: number, z: number, oct = 4) => {
    let a = 0
    let amp = 0.5
    let f = 1
    for (let i = 0; i < oct; i++) {
      a += n(x * f, y * f, z * f) * amp
      amp *= 0.5
      f *= 2
    }
    return a / (1 - Math.pow(0.5, oct))
  }
}

/**
 * 줄무늬 가스 행성 표면(정거원통 도법). 군집 색을 중심으로 이웃 색조·크림색 띠를 섞고,
 * 띠를 흔드는 소용돌이와 가는 결을 넣는다. variant마다 색 순서·띠 폭을 바꿔 같은 군집 안에서도 다양하게.
 */
export function gasPlanetTexture(base: THREE.Color, variant: number, seed: number): THREE.CanvasTexture {
  const W = 256
  const H = 128
  const c = document.createElement('canvas')
  c.width = W
  c.height = H
  const g = c.getContext('2d')!
  const img = g.createImageData(W, H)
  const nz = noise3(seed)
  const hsl = { h: 0, s: 0, l: 0 }
  base.getHSL(hsl)
  const h = hsl.h + (variant - 1) * 0.045
  const s = Math.max(0.25, Math.min(0.85, hsl.s))
  const mk = (dh: number, ss: number, l: number) => new THREE.Color().setHSL((h + dh + 1) % 1, Math.min(1, ss), l)
  const cream = new THREE.Color().setHSL((h * 0.4 + 0.09 * 0.6 + 1) % 1, 0.3, 0.8)
  const sets = [
    [mk(-0.05, s, 0.36), mk(0, s * 0.85, 0.55), mk(0.08, s * 0.6, 0.5), mk(0.03, s * 0.55, 0.72), cream],
    [cream, mk(0, s * 0.7, 0.62), mk(-0.06, s, 0.42), mk(0.05, s * 0.5, 0.7), mk(0, s * 0.9, 0.5)],
    [mk(0.04, s * 0.5, 0.68), mk(0, s, 0.46), cream, mk(-0.04, s * 0.7, 0.58), mk(0.1, s * 0.6, 0.4)],
  ]
  const pal = sets[variant % sets.length]
  const freq = [7, 10, 5.5][variant % 3]
  const out = new THREE.Color()
  const at = (t: number) => {
    const x = Math.max(0, Math.min(0.9999, t)) * (pal.length - 1)
    const i = Math.floor(x)
    return out.copy(pal[i]).lerp(pal[i + 1], x - i)
  }
  for (let y = 0; y < H; y++) {
    const v = y / H
    for (let x = 0; x < W; x++) {
      const th = (x / W) * Math.PI * 2
      const cx = Math.cos(th)
      const cz = Math.sin(th)
      const warp = (nz(cx * 1.8, v * 3, cz * 1.8, 3) - 0.5) * 1.7
      let t = nz(cx * 0.45, v * freq + warp, cz * 0.45, 3)
      t = (t - 0.5) * 1.8 + 0.5 + (nz(cx * 3, v * 40, cz * 3, 2) - 0.5) * 0.22
      at(t)
      const shade = 0.9 + 0.1 * Math.sin(v * Math.PI) // 극지방은 조금 어둡게
      const i = (y * W + x) * 4
      img.data[i] = out.r * shade * 255
      img.data[i + 1] = out.g * shade * 255
      img.data[i + 2] = out.b * shade * 255
      img.data[i + 3] = 255
    }
  }
  g.putImageData(img, 0, 0)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  t.wrapS = THREE.RepeatWrapping
  return t
}

/** 행성 가장자리에서 번지는 대기 빛(뒷면만 그려 행성 둘레 테두리가 된다). 인스턴스 행렬 지원 */
export function atmosphereMaterial(color: THREE.Color, strength = 1): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    uniforms: { glowColor: { value: color.clone().lerp(new THREE.Color(0xffffff), 0.25) }, strength: { value: strength } },
    vertexShader: /* glsl */ `
      varying vec3 vN;
      varying vec3 vV;
      void main() {
        mat4 im = mat4(1.0);
        #ifdef USE_INSTANCING
          im = instanceMatrix;
        #endif
        vec4 mv = modelViewMatrix * im * vec4(position, 1.0);
        vN = normalize(normalMatrix * mat3(im) * normal);
        vV = normalize(-mv.xyz);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform vec3 glowColor;
      uniform float strength;
      varying vec3 vN;
      varying vec3 vV;
      void main() {
        float rim = clamp(0.62 + dot(vN, vV), 0.0, 1.0);
        gl_FragColor = vec4(glowColor, pow(rim, 2.6) * 0.75 * strength);
      }`,
    side: THREE.BackSide,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  })
}

/** 항성의 빛 갈라짐(십자 광채) 텍스처 */
export function sparkleTexture(): THREE.CanvasTexture {
  const S = 128
  const c = document.createElement('canvas')
  c.width = c.height = S
  const g = c.getContext('2d')!
  const m = S / 2
  const ray = (w: number, len: number, a: number) => {
    const grad = g.createLinearGradient(m - len, m, m + len, m)
    grad.addColorStop(0, 'rgba(255,255,255,0)')
    grad.addColorStop(0.5, `rgba(255,255,255,${a})`)
    grad.addColorStop(1, 'rgba(255,255,255,0)')
    g.fillStyle = grad
    g.fillRect(m - len, m - w / 2, len * 2, w)
  }
  g.save()
  ray(3, 64, 1)
  g.translate(m, m)
  g.rotate(Math.PI / 2)
  g.translate(-m, -m)
  ray(3, 64, 1)
  g.translate(m, m)
  g.rotate(Math.PI / 4)
  g.translate(-m, -m)
  ray(1.5, 34, 0.55)
  g.translate(m, m)
  g.rotate(Math.PI / 2)
  g.translate(-m, -m)
  ray(1.5, 34, 0.55)
  g.restore()
  const core = g.createRadialGradient(m, m, 0, m, m, 18)
  core.addColorStop(0, 'rgba(255,255,255,1)')
  core.addColorStop(1, 'rgba(255,255,255,0)')
  g.fillStyle = core
  g.fillRect(0, 0, S, S)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  return t
}

/** 항성 표면: 가운데가 하얗게 타오르고 가장자리로 갈수록 군집 색(주연 감광 반대 효과) */
export function starMaterial(color: THREE.Color): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    uniforms: { starColor: { value: color.clone() }, time: { value: 0 } },
    vertexShader: /* glsl */ `
      varying vec3 vN;
      varying vec3 vV;
      varying vec3 vP;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        vN = normalize(normalMatrix * normal);
        vV = normalize(-mv.xyz);
        vP = position;
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform vec3 starColor;
      uniform float time;
      varying vec3 vN;
      varying vec3 vV;
      varying vec3 vP;
      void main() {
        float f = clamp(dot(vN, vV), 0.0, 1.0);
        // 표면이 은근히 끓어오르는 무늬
        float boil = sin(vP.x * 5.0 + time * 1.3) * sin(vP.y * 6.0 - time * 1.1) * sin(vP.z * 5.5 + time * 0.9);
        vec3 hot = mix(starColor * 1.25, vec3(1.0, 0.98, 0.94), pow(f, 1.6));
        gl_FragColor = vec4(hot * (0.92 + boil * 0.08), 1.0);
      }`,
  })
}
