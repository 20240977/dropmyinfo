// 3D 탐험의 우주 배경: 어두운 하늘에 촘촘한 별, 별자리(북두칠성·카시오페이아·오리온·백조자리) 모양의 밝은 별.
// 바탕과 별 가루는 셰이더로 정육면체 지도(큐브맵)에 한 번만 그려 scene.background로 쓴다 → 매 프레임 비용 없음.
// 그 앞에 실제 3D 점으로 된 별을 두어 깊이감을 준다. 노드 2,000개 성능 목표(30fps 이상)를 해치지 않는다.
import * as THREE from 'three'

/** 가장자리가 부드럽게 사라지는 둥근 점 텍스처(별·후광 공용) */
function softDot(): THREE.CanvasTexture {
  const c = document.createElement('canvas')
  c.width = c.height = 64
  const g = c.getContext('2d')!
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32)
  grad.addColorStop(0, 'rgba(255,255,255,1)')
  grad.addColorStop(0.25, 'rgba(255,255,255,0.75)')
  grad.addColorStop(0.6, 'rgba(255,255,255,0.15)')
  grad.addColorStop(1, 'rgba(255,255,255,0)')
  g.fillStyle = grad
  g.fillRect(0, 0, 64, 64)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  return t
}

/** 같은 시드면 같은 하늘(화면 비교·시험이 흔들리지 않게) */
function rng(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0
    return s / 4294967296
  }
}

// 하늘 방향(d)마다 바탕색과 작은 별 가루를 계산한다. 색은 화면에 보일 sRGB 값으로 고르고 마지막에 선형으로 바꾼다.
const NEBULA_FRAG = /* glsl */ `
  varying vec3 vDir;
  float hash(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.x + p.y) * p.z);
  }
  float noise(vec3 x) {
    vec3 i = floor(x);
    vec3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
      mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y),
      f.z);
  }
  float fbm(vec3 p) {
    float a = 0.0;
    float w = 0.5;
    for (int i = 0; i < 4; i++) {
      a += w * noise(p);
      p = p * 2.03 + vec3(1.7, 9.2, 3.1);
      w *= 0.5;
    }
    return a;
  }
  void main() {
    vec3 d = normalize(vDir);
    // 바탕: 거의 검은 남색, 아주 완만하게만 밝기가 달라진다(구름·성운 없음)
    vec3 col = mix(vec3(0.018, 0.022, 0.045), vec3(0.035, 0.042, 0.08), smoothstep(0.3, 0.7, fbm(d * 1.1 + 2.0)));

    // 아주 작은 둥근 별 가루
    vec3 sp = d * 640.0;
    vec3 cell = floor(sp);
    float h = hash(cell);
    float dot0 = smoothstep(0.5, 0.0, length(fract(sp) - 0.5));
    col += vec3(0.85, 0.9, 1.0) * step(0.996, h) * dot0 * (0.4 + 0.6 * hash(cell + 3.1));

    col = clamp(col, 0.0, 1.0);
    gl_FragColor = vec4(pow(col, vec3(2.2)), 1.0);
  }`

/** 별 하늘을 큐브맵에 한 번 그린다 */
function bakeSky(renderer: THREE.WebGLRenderer, size: number): THREE.WebGLCubeRenderTarget {
  const rt = new THREE.WebGLCubeRenderTarget(size, { generateMipmaps: false })
  rt.texture.colorSpace = THREE.SRGBColorSpace // 어두운 색의 계단 현상을 줄인다
  const tmpScene = new THREE.Scene()
  const geo = new THREE.SphereGeometry(100, 64, 32)
  const mat = new THREE.ShaderMaterial({
    vertexShader: /* glsl */ `
      varying vec3 vDir;
      void main() {
        vDir = position;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: NEBULA_FRAG,
    side: THREE.BackSide,
    depthWrite: false,
  })
  tmpScene.add(new THREE.Mesh(geo, mat))
  const cam = new THREE.CubeCamera(1, 1000, rt)
  cam.update(renderer, tmpScene)
  geo.dispose()
  mat.dispose()
  return rt
}

// 별자리는 밝은 별의 배치만 남긴다(이름표·잇는 선 없음)
type Constellation = { name: string; at: [number, number]; scale: number; stars: Array<[number, number]> }

const CONSTELLATIONS: Constellation[] = [
  {
    name: '북두칠성',
    at: [-72, 72],
    scale: 11,
    stars: [[0, 0.5], [0, 0], [0.9, -0.2], [1.0, 0.35], [1.9, 0.5], [2.7, 0.6], [3.5, 0.25]],
  },
  {
    name: '카시오페이아자리',
    at: [38, 100],
    scale: 10,
    stars: [[0, 0], [0.7, -0.8], [1.4, -0.2], [2.1, -0.9], [2.8, 0]],
  },
  {
    name: '오리온자리',
    at: [62, -50],
    scale: 11,
    stars: [[-1.0, 1.6], [1.0, 1.4], [0, 2.3], [-0.35, 0], [0, 0.1], [0.35, 0.2], [-0.8, -1.6], [1.1, -1.4]],
  },
  {
    name: '백조자리',
    at: [-62, -68],
    scale: 11,
    stars: [[0, 1.7], [0, 0.4], [0, -0.6], [0, -1.8], [-1.4, 0.9], [-0.7, 0.6], [0.7, 0.2], [1.4, -0.1]],
  },
]

const STAR_COLORS = [0xffffff, 0xe6ecff, 0xc9d6ff, 0xfff1e0, 0xffd9e4]

export type Space = { update: (t: number) => void; glow: (color: THREE.Color, size: number) => THREE.Sprite; dispose: () => void }

export function createSpace(scene: THREE.Scene, renderer: THREE.WebGLRenderer, reduceMotion: boolean): Space {
  const rand = rng(20261129)
  const tex = softDot()
  const sky = new THREE.Group()
  scene.add(sky)
  const toDispose: Array<{ dispose: () => void }> = [tex]

  const skyMap = bakeSky(renderer, 1024)
  toDispose.push(skyMap)
  scene.background = skyMap.texture

  const points = (count: number, place: () => [number, number, number], size: number, opacity: number, colorOf: () => number) => {
    const pos = new Float32Array(count * 3)
    const col = new Float32Array(count * 3)
    const c = new THREE.Color()
    for (let i = 0; i < count; i++) {
      pos.set(place(), i * 3)
      c.setHex(colorOf())
      col.set([c.r, c.g, c.b], i * 3)
    }
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3))
    geo.setAttribute('color', new THREE.BufferAttribute(col, 3))
    const mat = new THREE.PointsMaterial({
      size,
      map: tex,
      vertexColors: true,
      transparent: true,
      opacity,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      fog: false,
      sizeAttenuation: true,
    })
    toDispose.push(geo, mat)
    sky.add(new THREE.Points(geo, mat))
    return mat
  }

  // 반지름 170~260 구 껍질에 고르게 뿌린 3D 별(성운 앞에서 반짝인다)
  const onShell = (r: number): [number, number, number] => {
    const u = rand() * 2 - 1
    const a = rand() * Math.PI * 2
    const s = Math.sqrt(1 - u * u)
    return [r * s * Math.cos(a), r * u, r * s * Math.sin(a)]
  }
  const far = points(
    2400,
    () => onShell(180 + rand() * 80),
    1.3,
    0.8,
    () => STAR_COLORS[Math.floor(rand() * STAR_COLORS.length)],
  )
  const bright = points(
    220,
    () => onShell(170 + rand() * 60),
    3.0,
    1,
    () => STAR_COLORS[Math.floor(rand() * 3)],
  )

  // 별자리: 화면 쪽 하늘(카메라는 -z를 본다)의 네 귀퉁이에 둔다. 좌표는 실제 모양을 단순화한 것
  const R = 235
  const onSky = (x: number, y: number) => new THREE.Vector3(x, y, -Math.sqrt(Math.max(R * R - x * x - y * y, 1)))
  const starPts: number[] = []
  for (const c of CONSTELLATIONS)
    for (const [u, v] of c.stars) {
      const p = onSky(c.at[0] + u * c.scale, c.at[1] + v * c.scale)
      starPts.push(p.x, p.y, p.z)
    }
  const sg = new THREE.BufferGeometry()
  sg.setAttribute('position', new THREE.Float32BufferAttribute(starPts, 3))
  const sm = new THREE.PointsMaterial({ size: 5, map: tex, color: 0xf4f7ff, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: false })
  sky.add(new THREE.Points(sg, sm))
  toDispose.push(sg, sm)

  const glowMats: THREE.SpriteMaterial[] = []
  return {
    // 밝은 별의 반짝임(성운은 고정)
    update(t: number) {
      if (reduceMotion) return
      bright.opacity = 0.75 + Math.sin(t * 0.002) * 0.25
      far.opacity = 0.75 + Math.sin(t * 0.0013 + 1) * 0.08
      sm.opacity = 0.85 + Math.sin(t * 0.0017 + 2) * 0.15
    },
    // 군집 중심 항성의 후광(군집 색)
    glow(color: THREE.Color, size: number) {
      const mat = new THREE.SpriteMaterial({ map: tex, color, transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending })
      glowMats.push(mat)
      const s = new THREE.Sprite(mat)
      s.scale.set(size, size, 1)
      return s
    },
    dispose() {
      scene.remove(sky)
      scene.background = null
      toDispose.forEach((d) => d.dispose())
      glowMats.forEach((m) => m.dispose())
    },
  }
}
