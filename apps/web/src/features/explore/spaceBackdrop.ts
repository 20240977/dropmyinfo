// 3D 탐험의 우주 배경: 반짝이는 별, 하늘을 가로지르는 은하수 띠와 성운, 군집 중심의 은하 후광.
// 모두 점(Points)·스프라이트 몇 개로 그려 노드 2,000개 성능 목표(60fps)를 해치지 않게 한다.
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

const STAR_COLORS = [0xffffff, 0xdfe8ff, 0xbcd0ff, 0xfff1d6, 0xffd9b0]

export type Space = { update: (t: number) => void; glow: (color: THREE.Color, size: number) => THREE.Sprite; dispose: () => void }

export function createSpace(scene: THREE.Scene, reduceMotion: boolean): Space {
  const rand = rng(20261129)
  const gauss = () => (rand() + rand() + rand() + rand() - 2) / 2 // 대략 정규 분포(-1~1)
  const tex = softDot()
  const sky = new THREE.Group()
  // 은하수 띠(띠는 sky의 XZ 평면)를 카메라 정면에서 화면을 대각선으로 가로지르게 기울인다
  sky.rotation.set(0.18, 0, -0.5)
  scene.add(sky)
  // 띠 자신의 축(로컬 y)으로만 아주 천천히 돈다 → 띠가 화면 밖으로 벗어나지 않는다
  const spin = new THREE.Group()
  sky.add(spin)
  const toDispose: Array<{ dispose: () => void }> = [tex]

  const points = (count: number, place: (i: number) => [number, number, number], size: number, opacity: number, colorOf: (i: number) => number) => {
    const pos = new Float32Array(count * 3)
    const col = new Float32Array(count * 3)
    const c = new THREE.Color()
    for (let i = 0; i < count; i++) {
      const [x, y, z] = place(i)
      pos.set([x, y, z], i * 3)
      c.setHex(colorOf(i))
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
    const p = new THREE.Points(geo, mat)
    spin.add(p)
    return mat
  }

  // 1) 하늘 전체의 별: 반지름 180~260 구 껍질에 고르게
  const onShell = (r: number): [number, number, number] => {
    const u = rand() * 2 - 1
    const a = rand() * Math.PI * 2
    const s = Math.sqrt(1 - u * u)
    return [r * s * Math.cos(a), r * u, r * s * Math.sin(a)]
  }
  const far = points(
    2600,
    () => onShell(180 + rand() * 80),
    1.6,
    0.85,
    () => STAR_COLORS[Math.floor(rand() * STAR_COLORS.length)],
  )
  const bright = points(
    260,
    () => onShell(170 + rand() * 60),
    3.4,
    1,
    () => STAR_COLORS[Math.floor(rand() * 3)],
  )

  // 2) 은하수: 큰 원 둘레에 몰린 별(띠 두께는 정규 분포), 가운데로 갈수록 빽빽하고 따뜻한 색
  // 정면(카메라 쪽 -z, 각도 -π/2)에 별이 더 몰리게: 은하 중심부가 화면에 보인다
  const band = (r: number, spread: number): [number, number, number] => {
    const a = rand() < 0.65 ? -Math.PI / 2 + gauss() * 1.3 : rand() * Math.PI * 2
    const lat = gauss() * spread
    return [r * Math.cos(a) * Math.cos(lat), r * Math.sin(lat), r * Math.sin(a) * Math.cos(lat)]
  }
  points(
    11000,
    () => band(200 + rand() * 30, 0.1),
    1.7,
    0.6,
    () => (rand() < 0.3 ? 0xffe2bd : rand() < 0.5 ? 0xd7e3ff : 0xffffff),
  )
  points(
    3200,
    () => band(195, 0.04),
    2.6,
    0.7,
    () => (rand() < 0.5 ? 0xfff3df : 0xe8eeff),
  )

  // 3) 성운 구름: 띠를 따라 흐릿하고 큰 색 덩어리
  const nebulaColors = [0x6b4cff, 0x2f8cff, 0xff5fa8, 0x8a5cff, 0x3ec9ff]
  for (let i = 0; i < 44; i++) {
    const mat = new THREE.SpriteMaterial({
      map: tex,
      color: nebulaColors[i % nebulaColors.length],
      transparent: true,
      opacity: 0.16 + rand() * 0.16,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      fog: false,
    })
    const s = new THREE.Sprite(mat)
    const [x, y, z] = band(205, 0.06)
    s.position.set(x, y, z)
    const k = 45 + rand() * 80
    s.scale.set(k * 1.8, k, 1)
    spin.add(s)
    toDispose.push(mat)
  }

  // 4) 은하 중심부: 정면 띠 위에 따뜻하게 빛나는 덩어리
  for (const [k, op, col] of [
    [150, 0.12, 0xffd9a8],
    [90, 0.14, 0xffe9c9],
    [45, 0.16, 0xfff6e8],
  ] as const) {
    const mat = new THREE.SpriteMaterial({ map: tex, color: col, transparent: true, opacity: op, depthWrite: false, blending: THREE.AdditiveBlending, fog: false })
    const s = new THREE.Sprite(mat)
    s.position.set(0, 0, -200)
    s.scale.set(k * 2.2, k, 1)
    spin.add(s)
    toDispose.push(mat)
  }

  const glowMats: THREE.SpriteMaterial[] = []
  return {
    // 아주 천천히 도는 하늘과, 밝은 별의 반짝임
    update(t: number) {
      if (reduceMotion) return
      spin.rotation.y = t * 0.0000015
      bright.opacity = 0.75 + Math.sin(t * 0.002) * 0.25
      far.opacity = 0.8 + Math.sin(t * 0.0013 + 1) * 0.08
    },
    // 군집 중심의 은하 후광(군집 색)
    glow(color: THREE.Color, size: number) {
      const mat = new THREE.SpriteMaterial({ map: tex, color, transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending })
      glowMats.push(mat)
      const s = new THREE.Sprite(mat)
      s.scale.set(size, size, 1)
      return s
    },
    dispose() {
      scene.remove(sky)
      toDispose.forEach((d) => d.dispose())
      glowMats.forEach((m) => m.dispose())
    },
  }
}
