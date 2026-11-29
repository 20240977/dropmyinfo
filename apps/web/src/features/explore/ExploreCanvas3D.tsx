import { useEffect, useRef } from 'react'
import * as THREE from 'three'
import type { Graph } from './api'
import { createSpace } from './spaceBackdrop'
import { atmosphereMaterial, gasPlanetTexture, sparkleTexture, starMaterial } from './celestial'

// SCR-VIZ-001 3D 지식 공간 (프로토타입 initGraph, 구현설계서 14.2, FR-VIZ-001~005·008·011·013, NFR-PERF-005·006)
// - 군집 중심은 원 위 균등 배치, 노드는 황금각(2.399rad) 나선 배치. 군집마다 첫 노드가 대표(큰 구).
// - 작은 노드는 군집별 InstancedMesh 한 개로 그린다(노드 2,000개에서도 그리기 호출은 군집 수 × 2).
// - 라벨은 DOM 버튼: 매 프레임 대표 노드를 화면 좌표로 투영하고 경계 안으로, 겹치면 아래로 민다. 라벨 클릭 = 군집 선택.
// - 드래그 회전, 휠 확대, 레이캐스트 선택. prefers-reduced-motion이면 자동 회전 끔. 픽셀 비율 최대 1.5.
// - WebGL을 만들 수 없으면 onFallback(원인)으로 2D 전환. 언마운트 때 렌더러·기하·재질·관찰자 해제.

export const MAX_3D_NODES = 2000
const GOLDEN = 2.399

export type Layout = { key: string; nodes: Array<{ id: string; x: number; y: number; z: number; main: boolean }> }

// 노드 상한(FR-VIZ-005): 군집마다 같은 몫으로 자르고 나머지는 군집 수로만 보여 준다
export function layoutGraph(graph: Graph, max = MAX_3D_NODES): Layout[] {
  const n = graph.clusters.length
  const per = Math.max(1, Math.floor(max / Math.max(n, 1)))
  return graph.clusters.map((c, ci) => {
    const angle = (ci / Math.max(n, 1)) * Math.PI * 2
    const cx = Math.cos(angle) * 18
    const cy = Math.sin(angle) * 12
    const cz = ci % 2 ? -3 : 3
    return {
      key: c.key,
      nodes: c.nodes.slice(0, per).map((node, i) => {
        const a = i * GOLDEN
        const d = i === 0 ? 0 : 3 + Math.sqrt(i) * 2.2
        return { id: node.id, x: cx + Math.cos(a) * d, y: cy + Math.sin(a) * d * 0.62, z: cz + Math.sin(a * 0.7) * 4, main: i === 0 }
      }),
    }
  })
}

// 라벨 겹침 보정: 위에서부터 차례로 놓고, 앞 라벨과 겹치면 아래로 민다
export function resolveLabels(boxes: Array<{ x: number; y: number; w: number; h: number }>): Array<{ x: number; y: number }> {
  const order = boxes.map((b, i) => ({ ...b, i })).sort((a, b) => a.y - b.y)
  const placed: Array<{ x: number; y: number; w: number; h: number; i: number }> = []
  for (const b of order) {
    let y = b.y
    for (const p of placed) {
      if (Math.abs(p.x - b.x) < (p.w + b.w) / 2 && Math.abs(p.y - y) < (p.h + b.h) / 2) y = p.y + (p.h + b.h) / 2 + 4
    }
    placed.push({ ...b, y })
  }
  const out = new Array<{ x: number; y: number }>(boxes.length)
  for (const p of placed) out[p.i] = { x: p.x, y: p.y }
  return out
}

export function webglAvailable(): string | null {
  try {
    const c = document.createElement('canvas')
    const ctx = c.getContext('webgl2') ?? c.getContext('webgl')
    return ctx ? null : '이 브라우저에서 WebGL을 쓸 수 없습니다'
  } catch {
    return 'WebGL을 시작하지 못했습니다'
  }
}

export function ExploreCanvas3D({
  graph,
  cluster,
  nodeId,
  onSelectCluster,
  onSelectNode,
  onFallback,
  highlight = [],
}: {
  graph: Graph
  cluster: string | null
  nodeId: string | null
  highlight?: string[]
  onSelectCluster: (key: string) => void
  onSelectNode: (id: string, cluster: string) => void
  onFallback: (reason: string) => void
}) {
  const stageRef = useRef<HTMLDivElement>(null)
  const labelRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const selRef = useRef<{ cluster: string | null; nodeId: string | null }>({ cluster, nodeId })
  const hlRef = useRef<string[]>(highlight)
  hlRef.current = highlight
  const cb = useRef({ onSelectCluster, onSelectNode, onFallback })
  selRef.current = { cluster, nodeId }
  cb.current = { onSelectCluster, onSelectNode, onFallback }

  useEffect(() => {
    const stage = stageRef.current
    if (!stage) return
    const reason = webglAvailable()
    if (reason) {
      cb.current.onFallback(reason)
      return
    }
    const canvas = document.createElement('canvas')
    canvas.className = 'three-canvas'
    canvas.setAttribute('aria-hidden', 'true')
    stage.prepend(canvas)
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true })
    } catch (e) {
      canvas.remove()
      cb.current.onFallback(`WebGL을 시작하지 못했습니다 (${e instanceof Error ? e.message : '알 수 없는 원인'})`)
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5))
    const scene = new THREE.Scene()
    scene.fog = new THREE.FogExp2(0x0b1022, 0.008) // 우주: 먼 노드는 남색 어둠 속으로
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 500)
    camera.position.set(0, 2, 58)
    const group = new THREE.Group()
    scene.add(group)
    // 우주 배경(성운 하늘·별)과 군집 후광 (spaceBackdrop.ts)
    const space = createSpace(scene, renderer, window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false)

    const layouts = layoutGraph(graph)
    const disposables: Array<{ dispose: () => void }> = []
    // 천체(celestial.ts): 군집 중심은 항성, 자료는 줄무늬 가스 행성. 빛은 오른쪽 앞에서 와 왼쪽이 밤이 된다
    const smallGeo = new THREE.SphereGeometry(0.48, 20, 14)
    const mainGeo = new THREE.SphereGeometry(1.6, 32, 20)
    const ringGeo2 = new THREE.RingGeometry(0.66, 1.0, 40)
    const sparkTex = sparkleTexture()
    disposables.push(smallGeo, mainGeo, ringGeo2, sparkTex)
    scene.add(new THREE.HemisphereLight(0x9aa8d8, 0x1a1428, 0.45))
    const sun = new THREE.DirectionalLight(0xfff4e8, 3.4)
    sun.position.set(0.85, 0.35, 0.65)
    scene.add(sun)
    const stars: Array<{ mat: THREE.ShaderMaterial; halo: THREE.Sprite; spark: THREE.Sprite; phase: number }> = []
    const jitter = new THREE.Color()
    const VARIANTS = 3
    const q = new THREE.Quaternion()
    const e3 = new THREE.Euler()
    const sc = new THREE.Vector3()
    const pv = new THREE.Vector3()
    const pickables: THREE.Object3D[] = []
    const mainNodes: Record<string, THREE.Object3D> = {}
    const instanceIds: Record<string, string[]> = {}
    const positions = new Map<string, THREE.Vector3>()
    const m4 = new THREE.Matrix4()

    layouts.forEach((lay, ci) => {
      const color = new THREE.Color(graph.clusters[ci].color)
      const mainMat = starMaterial(color)
      // 같은 군집 안에서도 색 조합 3가지로 나눠 그린다(군집 색은 유지)
      const planetMats = Array.from({ length: VARIANTS }, (_, v) => {
        const tex = gasPlanetTexture(color, v, 7 + ci * 31 + v * 101)
        const m = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.9, metalness: 0, emissive: color, emissiveIntensity: 0.05 })
        disposables.push(tex, m)
        return m
      })
      const atmoMat = atmosphereMaterial(color, 0.85)
      const ringMat2 = new THREE.MeshBasicMaterial({ color: color.clone().lerp(new THREE.Color(0xf3e6d6), 0.55), transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false })
      disposables.push(mainMat, atmoMat, ringMat2)
      const small = lay.nodes.filter((n) => !n.main)
      const main = lay.nodes.find((n) => n.main)
      if (main) {
        const mesh = new THREE.Mesh(mainGeo, mainMat)
        mesh.position.set(main.x, main.y, main.z)
        mesh.userData = { cluster: lay.key, id: main.id }
        group.add(mesh)
        const halo = space.glow(color, 11)
        halo.position.copy(mesh.position)
        group.add(halo)
        const sparkMat = new THREE.SpriteMaterial({ map: sparkTex, color: color.clone().lerp(new THREE.Color(0xffffff), 0.6), transparent: true, opacity: 0.85, depthWrite: false, blending: THREE.AdditiveBlending })
        disposables.push(sparkMat)
        const spark = new THREE.Sprite(sparkMat)
        spark.position.copy(mesh.position)
        spark.scale.setScalar(9)
        group.add(spark)
        stars.push({ mat: mainMat, halo, spark, phase: ci * 1.7 })
        pickables.push(mesh)
        mainNodes[lay.key] = mesh
        positions.set(main.id, mesh.position.clone())
      }
      if (small.length) {
        const atmo = new THREE.InstancedMesh(smallGeo, atmoMat, small.length)
        const ringed: THREE.Matrix4[] = []
        const r = rngFor(ci)
        const byVariant: Array<Array<{ id: string; m: THREE.Matrix4 }>> = Array.from({ length: VARIANTS }, () => [])
        small.forEach((n, k) => {
          // 행성마다 크기·자전축을 조금씩 다르게
          const s = 0.8 + r() * 0.5
          e3.set((r() - 0.5) * 0.5, r() * Math.PI * 2, (r() - 0.5) * 0.5)
          q.setFromEuler(e3)
          pv.set(n.x, n.y, n.z)
          m4.compose(pv, q, sc.setScalar(s))
          byVariant[k % VARIANTS].push({ id: n.id, m: m4.clone() })
          atmo.setMatrixAt(k, m4.clone().multiply(new THREE.Matrix4().makeScale(1.2, 1.2, 1.2)))
          if (r() < 0.08) {
            e3.set(Math.PI / 2 + (r() - 0.5) * 0.7, 0, (r() - 0.5) * 0.7)
            ringed.push(new THREE.Matrix4().compose(pv, q.setFromEuler(e3), sc.setScalar(s)))
          }
          positions.set(n.id, new THREE.Vector3(n.x, n.y, n.z))
        })
        group.add(atmo)
        if (ringed.length) {
          const rings = new THREE.InstancedMesh(ringGeo2, ringMat2, ringed.length)
          ringed.forEach((mm, k) => rings.setMatrixAt(k, mm))
          group.add(rings)
        }
        byVariant.forEach((list, v) => {
          if (!list.length) return
          const inst = new THREE.InstancedMesh(smallGeo, planetMats[v], list.length)
          list.forEach((it, k) => {
            inst.setMatrixAt(k, it.m)
            inst.setColorAt(k, jitter.setHSL(0, 0, 0.9 + r() * 0.2))
          })
          inst.userData = { cluster: lay.key }
          instanceIds[inst.uuid] = list.map((it) => it.id)
          group.add(inst)
          pickables.push(inst)
        })
      }
    })

    // 선택 표시: 흰 테두리 구
    const ringGeo = new THREE.SphereGeometry(1, 16, 12)
    const ringMat = new THREE.MeshBasicMaterial({ color: 0xffffff, wireframe: true, transparent: true, opacity: 0.85 })
    disposables.push(ringGeo, ringMat)
    const ring = new THREE.Mesh(ringGeo, ringMat)
    ring.visible = false
    group.add(ring)

    // 비슷한 자료 연결선 (SIMILAR_TO, 화면에 있는 자료끼리만)
    const linkPts: number[] = []
    for (const l of graph.links ?? []) {
      const a = positions.get(l.source)
      const b = positions.get(l.target)
      if (a && b) linkPts.push(a.x, a.y, a.z, b.x, b.y, b.z)
    }
    if (linkPts.length) {
      const lg = new THREE.BufferGeometry()
      lg.setAttribute('position', new THREE.Float32BufferAttribute(linkPts, 3))
      const lm = new THREE.LineBasicMaterial({ color: 0xbcc9ff, transparent: true, opacity: 0.18 })
      disposables.push(lg, lm)
      group.add(new THREE.LineSegments(lg, lm))
    }

    // 검색 결과 강조: 결과 노드마다 노란 표시, 카메라를 결과 중심으로 옮긴다(모션 감소면 즉시)
    const hlGeo = new THREE.SphereGeometry(0.9, 10, 8)
    const hlMat = new THREE.MeshBasicMaterial({ color: 0xffd666, wireframe: true })
    disposables.push(hlGeo, hlMat)
    let hlMesh: THREE.InstancedMesh | null = null
    let hlKey = ''
    const camTarget = new THREE.Vector3(0, 2, 58)
    let camMoving = false

    const size = () => {
      const r = stage.getBoundingClientRect()
      renderer.setSize(r.width, r.height, false)
      camera.aspect = r.width / Math.max(r.height, 1)
      camera.updateProjectionMatrix()
    }
    size()
    const ro = new ResizeObserver(size)
    ro.observe(stage)

    const ray = new THREE.Raycaster()
    const mouse = new THREE.Vector2()
    let dragging = false
    let moved = 0
    let px = 0
    let py = 0
    const down = (e: PointerEvent) => {
      dragging = true
      moved = 0
      px = e.clientX
      py = e.clientY
      canvas.setPointerCapture(e.pointerId)
    }
    const move = (e: PointerEvent) => {
      if (!dragging) return
      group.rotation.y += (e.clientX - px) * 0.006
      group.rotation.x += (e.clientY - py) * 0.004
      moved += Math.abs(e.clientX - px) + Math.abs(e.clientY - py)
      px = e.clientX
      py = e.clientY
    }
    const up = (e: PointerEvent) => {
      dragging = false
      if (moved > 6) return // 끌어서 돌린 것은 선택이 아니다
      const r = canvas.getBoundingClientRect()
      mouse.x = ((e.clientX - r.left) / r.width) * 2 - 1
      mouse.y = -((e.clientY - r.top) / r.height) * 2 + 1
      ray.setFromCamera(mouse, camera)
      const hit = ray.intersectObjects(pickables, false)[0]
      if (!hit) return
      const obj = hit.object
      const id = obj instanceof THREE.InstancedMesh && hit.instanceId !== undefined ? instanceIds[obj.uuid]?.[hit.instanceId] : (obj.userData.id as string)
      if (id) cb.current.onSelectNode(id, obj.userData.cluster as string)
    }
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      camera.position.z = Math.max(28, Math.min(90, camera.position.z + e.deltaY * 0.035))
    }
    canvas.addEventListener('pointerdown', down)
    canvas.addEventListener('pointermove', move)
    canvas.addEventListener('pointerup', up)
    canvas.addEventListener('wheel', wheel, { passive: false })

    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    const tmp = new THREE.Vector3()
    const updateLabels = () => {
      const r = stage.getBoundingClientRect()
      group.updateMatrixWorld(true)
      const keys = Object.keys(mainNodes)
      const boxes = keys.map((k) => {
        mainNodes[k].getWorldPosition(tmp)
        tmp.project(camera)
        const el = labelRefs.current[k]
        const w = el?.offsetWidth ?? 160
        const h = el?.offsetHeight ?? 58
        return {
          x: Math.max(w / 2 + 8, Math.min(r.width - w / 2 - 8, (tmp.x * 0.5 + 0.5) * r.width)),
          y: Math.max(h + 30, Math.min(r.height - 40, (-tmp.y * 0.5 + 0.5) * r.height)),
          w,
          h,
        }
      })
      resolveLabels(boxes).forEach((p, i) => {
        const el = labelRefs.current[keys[i]]
        if (el) {
          el.style.left = `${p.x}px`
          el.style.top = `${Math.min(p.y, r.height - 12)}px`
        }
      })
    }
    let raf = 0
    const applyHighlight = () => {
      const ids = hlRef.current.filter((id) => positions.has(id))
      const key = ids.join(',')
      if (key === hlKey) return
      hlKey = key
      if (hlMesh) {
        group.remove(hlMesh)
        hlMesh.dispose()
        hlMesh = null
      }
      if (!ids.length) return
      hlMesh = new THREE.InstancedMesh(hlGeo, hlMat, ids.length)
      const c = new THREE.Vector3()
      ids.forEach((id, k) => {
        const p = positions.get(id)!
        c.add(p)
        m4.makeTranslation(p.x, p.y, p.z)
        hlMesh!.setMatrixAt(k, m4)
      })
      group.add(hlMesh)
      c.divideScalar(ids.length)
      group.rotation.set(0, 0, 0)
      camTarget.set(c.x, c.y, c.z + 40)
      if (reduce) camera.position.copy(camTarget)
      else camMoving = true
    }
    const loop = () => {
      raf = requestAnimationFrame(loop)
      applyHighlight()
      if (camMoving) {
        camera.position.lerp(camTarget, 0.08)
        if (camera.position.distanceTo(camTarget) < 0.05) camMoving = false
      }
      if (!dragging && !reduce && !hlKey) group.rotation.y += 0.0005
      const sel = selRef.current.nodeId ? positions.get(selRef.current.nodeId) : undefined
      ring.visible = !!sel
      if (sel) {
        ring.position.copy(sel)
        const isMain = Object.values(mainNodes).some((m) => m.position.equals(sel))
        ring.scale.setScalar(isMain ? 2.1 : 0.9)
      }
      const now = performance.now()
      space.update(now)
      if (!reduce)
        for (const st of stars) {
          // 항성이 천천히 숨 쉬듯 빛난다
          const b = Math.sin(now * 0.0016 + st.phase)
          st.mat.uniforms.time.value = now * 0.001
          st.halo.scale.setScalar(11 + b * 1.4)
          st.spark.scale.setScalar(9 + b * 1.2)
          st.spark.material.rotation = now * 0.00008 + st.phase
        }
      renderer.render(scene, camera)
      updateLabels()
    }
    loop()

    return () => {
      cancelAnimationFrame(raf)
      ro.disconnect()
      canvas.removeEventListener('pointerdown', down)
      canvas.removeEventListener('pointermove', move)
      canvas.removeEventListener('pointerup', up)
      canvas.removeEventListener('wheel', wheel)
      group.traverse((o) => {
        if (o instanceof THREE.InstancedMesh) o.dispose()
      })
      disposables.forEach((d) => d.dispose())
      space.dispose()
      renderer.dispose()
      canvas.remove()
    }
  }, [graph])

  return (
    <div ref={stageRef} className="graph-stage three-stage" data-testid="three-stage">
      <div className="cluster-label-layer" aria-label="실제 자료 유형">
        {graph.clusters.map((c) => (
          <button
            key={c.key}
            ref={(el) => {
              labelRefs.current[c.key] = el
            }}
            type="button"
            className={`cluster-topic-label ${c.key === cluster ? 'active' : ''}`}
            style={{ ['--cluster-color' as string]: c.color }}
            aria-pressed={c.key === cluster}
            onClick={() => onSelectCluster(c.key)}
          >
            <strong>{c.title}</strong>
            <small>{c.count.toLocaleString()}개 실제 파일</small>
            <i className="label-swatch" aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  )
}

/** 군집별로 같은 모양이 나오도록 시드를 고정한 난수 */
function rngFor(seed: number) {
  let v = (seed * 2654435761 + 12345) >>> 0
  return () => {
    v = (v * 1664525 + 1013904223) >>> 0
    return v / 4294967296
  }
}
