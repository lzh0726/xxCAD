import {useEffect, useRef, useState} from 'react'
import * as THREE from 'three'
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js'
import {STLLoader} from 'three/examples/jsm/loaders/STLLoader.js'
import {toCreasedNormals} from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import './viewer.css'

type Props = {
  src?: string
  view: 'iso' | 'front' | 'top' | 'right'
  resetKey: number
  wireframe: boolean
  dimensions: boolean
  selected?: string | null
  onSelect?: (name: string | null) => void
  onInteractive?: (ready: boolean) => void
  onGeometry?: (info: {dimensions: [number, number, number], triangles: number}) => void
  zoom?: number
  unit?: string
}
type Part = {name: string, count: number, finish: string}
const directions = {iso: [0.54, -1, 0.4], front: [0, -1, 0], right: [1, 0, 0], top: [0, -0.00001, 1]}
const finishes: Record<string, [number, number, number]> = {
  alloy: [0xc1cad5, 0.52, 0.31], steel: [0x89939f, 0.82, 0.25],
  polished: [0xc7ced5, 0.9, 0.21], rubber: [0x252b33, 0.15, 0.48],
  copper: [0x6889bd, 0.35, 0.31], bolt: [0x657182, 0.73, 0.25],
}

// A small procedural studio environment keeps all reflections local.
function studio() {
  const width = 256, height = 128
  const pixels = new Float32Array(width * height * 4)
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const az = 2 * Math.PI * x / width
    const el = Math.PI * (y / height - 0.5)
    const stripe = Math.cos(az * 3 + 0.6)
    let light = (0.42 + 0.37 * Math.sin(el)) * (1.05 + 0.75 * Math.sin(az * 2 + 1))
    if (stripe > 0.6 && el > 0.10 && el < 1.25) light += 2.85
    if (Math.abs(el + 0.62) < 0.11) light += 1.4
    if (Math.abs(el - 0.06) < 0.08 || stripe < -0.9) light *= 0.13
    pixels.set([light * 0.99, light, light * 1.02, 1], (y * width + x) * 4)
  }
  const texture = new THREE.DataTexture(pixels, width, height, THREE.RGBAFormat, THREE.FloatType)
  texture.mapping = THREE.EquirectangularReflectionMapping
  texture.needsUpdate = true
  return texture
}

function material(finish: string, sample: boolean) {
  const [color, metalness, roughness] = finishes[finish]
  const m = new THREE.MeshStandardMaterial({color, metalness, roughness, side: THREE.DoubleSide})
  if (!sample) return m
  // Approximate local occlusion around the bore, casting and bolt seats in model coordinates.
  m.onBeforeCompile = shader => {
    shader.vertexShader = 'varying vec3 modelPoint;\n' + shader.vertexShader.replace(
      '#include <begin_vertex>', '#include <begin_vertex>\nmodelPoint = position;')
    shader.fragmentShader = 'varying vec3 modelPoint;\n' + shader.fragmentShader.replace(
      '#include <opaque_fragment>', `
        vec3 p = abs(modelPoint);
        float r = length(p.xz - vec2(0., 62.));
        float b = length(p.xy - vec2(70., 0.));
        float cavity = 1.0 - (0.96 - 0.36 * smoothstep(12.0, 33.0, p.y)) * (1.0 - smoothstep(25.1, 25.75, r));
        float contact = exp(-abs(p.z - 16.) * 0.28);
        float bolt = smoothstep(18., 20., p.z) * (1. - smoothstep(4.8, 6., b));
        float occlusion = 0.53 * contact * (exp(-max(0., b - 13.) * 0.32)
          + exp(-length(max(p.xy - vec2(50., 20.), 0.)) * 0.28));
        occlusion += 0.48 * exp(-length(vec2(r - 46., p.y - 20.0)) * 0.33);
        float brush = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
        outgoingLight *= cavity * max(0.08, 1.0 - 0.85 * bolt - occlusion) * (0.96 + 0.08 * brush);
        #include <opaque_fragment>
      `)
  }
  return m
}

const vec = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z)
type Point = THREE.Vector2

function annotations(ctx: CanvasRenderingContext2D, camera: THREE.OrthographicCamera,
                     box: THREE.Box3, sample: boolean, options: Props, w: number, h: number) {
  ctx.clearRect(0, 0, w, h)
  const project = (v: THREE.Vector3) => {
    v.project(camera)
    return new THREE.Vector2((v.x + 1) * w / 2, (1 - v.y) * h / 2)
  }
  const line = (a: Point, b: Point) => {
    ctx.beginPath()
    ctx.moveTo(a.x, a.y)
    ctx.lineTo(b.x, b.y)
    ctx.stroke()
  }
  const compact = w < 470
  const axis = new THREE.Vector2(w - (compact ? 34 : 49), h - (compact ? 95 : 44))
  const origin = project(vec(0, 0, 0))
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.font = '600 10px Arial'
  ;[vec(1, 0, 0), vec(0, 1, 0), vec(0, 0, 1)].forEach((v, i) => {
    const delta = project(v).sub(origin).multiplyScalar((camera.right - camera.left) / w / camera.zoom)
    if (delta.length() < 0.14) return
    ctx.fillStyle = ctx.strokeStyle = ['#d35d52', '#34a07c', '#497bcc'][i]
    ctx.lineWidth = 1.6
    const len = compact ? 24 : 36
    line(axis, axis.clone().addScaledVector(delta, len - 8))
    ctx.fillText('XYZ'[i], axis.x + len * delta.x, axis.y + len * delta.y)
  })
  if (!options.dimensions) return
  ctx.lineWidth = 0.85
  ctx.strokeStyle = '#616a77'
  ctx.fillStyle = '#465263'
  ctx.font = compact ? '500 11px "Segoe UI", Arial' : '500 13px "Segoe UI", Arial'
  const arrow = (start: Point, dir: Point) => {
    ctx.beginPath()
    ctx.moveTo(start.x, start.y)
    for (const side of [-1.85, 1.85]) {
      ctx.lineTo(start.x + dir.x * 8 + side * dir.y, start.y + dir.y * 8 - side * dir.x)
    }
    ctx.fill()
  }
  const measure = (a: Point, b: Point, offset: Point, label: string) => {
    const u = a.clone().add(offset), v = b.clone().add(offset)
    const d = v.clone().sub(u)
    const span = d.length()
    const gap = ctx.measureText(label).width / 2 + 7
    if (span < gap * 2 + 35) return
    d.normalize()
    const ext = offset.clone().normalize().multiplyScalar(5)
    line(a.add(ext), u.clone().add(ext))
    line(b.add(ext), v.clone().add(ext))
    line(u, u.clone().addScaledVector(d, span / 2 - gap))
    line(v, v.clone().addScaledVector(d, gap - span / 2))
    arrow(u, d)
    arrow(v, d.negate())
    ctx.save()
    ctx.translate((u.x + v.x) / 2, (u.y + v.y) / 2)
    ctx.rotate(Math.atan(d.y / d.x))
    ctx.fillText(label, 0, -0.5)
    ctx.restore()
  }
  const {min, max} = box
  const size = box.getSize(new THREE.Vector3())
  const fmt = (n: number) => Number(n.toFixed(2)).toString() + (options.unit ? ' ' + options.unit : '')
  const dir = camera.getWorldDirection(new THREE.Vector3())
  const x = dir.x <= 0 ? min.x : max.x, y = dir.y >= 0 ? min.y : max.y
  const side = Math.abs(dir.x) > 0.93
  const a = project(vec(x, y, min.z))
  const b = side ? project(vec(x, y === min.y ? max.y : min.y, min.z))
    : project(vec(x === min.x ? max.x : min.x, y, min.z))
  const offset = new THREE.Vector2(a.y - b.y, b.x - a.x).normalize()
  measure(a, b, offset.multiplyScalar(offset.y < 0 ? -22 : 22), fmt(side ? size.y : size.x))
  const foot = project(vec(x, y, min.z))
  const above = Math.abs(dir.z) > 0.95
  const top = above ? project(vec(x, y === min.y ? max.y : min.y, min.z))
    : project(vec(x, y, max.z))
  if (sample && !above && !side) {
    top.y = project(vec(0, y, max.z)).y
    foot.y = project(vec(0, y, min.z)).y
  }
  measure(foot, top, new THREE.Vector2(foot.x > w / 2 ? 28 : -28, 0), fmt(above ? size.y : sample ? 112 : size.z))
  if (sample && Math.abs(dir.y) > 0.45) {
    const anchor = project(vec(dir.y > 0 ? 16 : -16, y, 81.2))
    const bend = new THREE.Vector2(Math.min(w - 72, anchor.x + Math.max(101, w * 0.16)), Math.max(82, anchor.y - 86))
    arrow(anchor, bend.clone().sub(anchor).normalize())
    line(anchor, bend)
    line(bend, new THREE.Vector2(bend.x + 58, bend.y))
    ctx.fillText('Ø50', bend.x + 29, bend.y - 11)
  }
}

async function load(src: string | undefined, signal: AbortSignal) {
  const get = async (path: string) => {
    const response = await fetch(path, {signal})
    if (!response.ok) throw Error('加载失败')
    return response
  }
  const [data, manifest] = await Promise.all([
    get(src || '/models/bearing.stl').then(r => r.arrayBuffer()),
    src ? null : get('/models/bearing.json').then(r => r.json() as Promise<Part[]>),
  ])
  signal.throwIfAborted()
  const geo = new STLLoader().parse(data)
  const pos = geo.getAttribute('position')
  geo.computeBoundingBox()
  const box = geo.boundingBox!
  const span = box.getSize(new THREE.Vector3()).length()
  if (!Number.isFinite(span) || span <= 0) throw Error('模型几何无效')
  if (manifest) toCreasedNormals(geo, Math.PI / 6)
  else geo.computeVertexNormals()
  geo.clearGroups()
  const parts = manifest ?? [{name: '模型实体', count: pos.count / 3, finish: 'alloy'}]
  let offset = 0
  const materials = parts.map(({count, finish}, i) => {
    geo.addGroup(offset, count * 3, i)
    offset += count * 3
    return material(finish, !!manifest)
  })
  return {mesh: new THREE.Mesh(geo, materials), parts, box, span}
}

function createViewer(host: HTMLDivElement, model: Awaited<ReturnType<typeof load>>, props: Props) {
  const {mesh, box, span, parts} = model
  const canvas = document.createElement('canvas')
  const gl = canvas.getContext('webgl2', {antialias: true, alpha: true})
  if (!gl) throw Error('WebGL 2 不可用')
  const renderer = new THREE.WebGLRenderer({canvas, context: gl, alpha: true})
  const scene = new THREE.Scene()
  scene.environment = studio()
  const light = new THREE.DirectionalLight(0xfff9ef, 2.1)
  light.position.set(-2, -3, 4)
  scene.add(mesh, light)
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, span / 100, span * 10)
  camera.up.set(0, 0, 1)
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 0.88
  renderer.setPixelRatio(Math.min(devicePixelRatio * 1.5, 2))
  const overlay = document.createElement('canvas')
  const context = overlay.getContext('2d')!
  const shadow = document.createElement('div')
  shadow.className = 'cad-contact'
  host.append(shadow, canvas, overlay)
  const controls = new OrbitControls(camera, canvas)
  controls.enablePan = false
  controls.minZoom = 0.25
  controls.maxZoom = 10
  const center = box.getCenter(new THREE.Vector3())
  const base = vec(center.x, center.y, box.min.z)
  const extents = box.getSize(new THREE.Vector3())
  let w = 0, h = 0
  function draw() {
    if (w <= 0 || h <= 0) return
    renderer.render(scene, camera)
    annotations(context, camera, box, !props.src, props, w, h)
    const p = base.clone().project(camera)
    const scale = camera.zoom * w / (camera.right - camera.left)
    const matrix = camera.matrixWorldInverse.elements
    shadow.style.display = matrix[10] > 0.02 && !props.wireframe ? '' : 'none'
    shadow.style.width = extents.x * scale + 'px'
    shadow.style.height = extents.y * scale + 'px'
    shadow.style.left = (p.x + 1) * w / 2 + 'px'
    shadow.style.top = (1 - p.y) * h / 2 + 'px'
    shadow.style.transform = `translate(-50%,-50%) matrix(${matrix[0]},${-matrix[1]},${matrix[4]},${-matrix[5]},0,0)`
  }
  function fit() {
    w = host.clientWidth
    h = host.clientHeight
    if (w <= 0 || h <= 0) return
    renderer.setSize(w, h)
    overlay.width = w * 2
    overlay.height = h * 2
    context.scale(2, 2)
    camera.position.copy(center).addScaledVector(new THREE.Vector3(...directions[props.view]), span * 2)
    controls.target.copy(center)
    camera.lookAt(center)
    camera.updateMatrixWorld()
    const projected = new THREE.Box2(), pt = new THREE.Vector3(), xy = new THREE.Vector2()
    const position = mesh.geometry.getAttribute('position')
    for (let i = 0; i < position.count; i++) {
      pt.fromBufferAttribute(position, i).applyMatrix4(camera.matrixWorldInverse)
      projected.expandByPoint(xy.set(pt.x, pt.y))
    }
    const dx = projected.max.x - projected.min.x, dy = projected.max.y - projected.min.y
    const header = !props.src && props.view === 'iso' && w >= 500 ? 48 : 84
    const footer = w < 500 ? 89 : 103
    const scale = Math.min(Math.max(w - 115, w * 0.65) / dx, Math.max(h - header - footer, h * 0.46) / dy)
    const cx = (projected.max.x + projected.min.x) / 2, cy = (projected.max.y + projected.min.y) / 2 + (header - footer) / (2 * scale)
    camera.left = cx - w / scale / 2
    camera.right = cx + w / scale / 2
    camera.top = cy + h / scale / 2
    camera.bottom = cy - h / scale / 2
    camera.zoom = props.zoom ?? 1
    camera.updateProjectionMatrix()
    controls.update()
    draw()
  }
  const down = new THREE.Vector2()
  canvas.onpointerdown = e => down.set(e.clientX, e.clientY)
  canvas.onpointerup = e => {
    if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4) return
    const rect = canvas.getBoundingClientRect()
    const ray = new THREE.Raycaster()
    ray.setFromCamera(new THREE.Vector2((e.clientX - rect.left) / w * 2 - 1, 1 - (e.clientY - rect.top) / h * 2), camera)
    const face = ray.intersectObject(mesh)[0]?.face
    const selected = face ? parts[face.materialIndex].name : null
    props.onSelect?.(selected === props.selected ? null : selected)
  }
  const observer = new ResizeObserver(fit)
  observer.observe(host)
  controls.addEventListener('change', draw)
  return {
    update(next: Props) {
      const reset = next.view !== props.view || next.resetKey !== props.resetKey
      const changed = next.zoom !== props.zoom || next.dimensions !== props.dimensions ||
        next.wireframe !== props.wireframe || next.selected !== props.selected || next.unit !== props.unit
      if (props.zoom !== next.zoom) {
        camera.zoom = THREE.MathUtils.clamp(camera.zoom * (next.zoom ?? 1) / (props.zoom ?? 1), 0.25, 10)
        camera.updateProjectionMatrix()
      }
      props = next
      mesh.material.forEach((m, i) => {
        m.wireframe = props.wireframe
        m.color.set(props.selected === parts[i].name ? 0x397fff : finishes[parts[i].finish][0])
      })
      if (reset) fit()
      else if (changed) draw()
    },
    dispose() {
      observer.disconnect()
      controls.dispose()
      mesh.geometry.dispose()
      mesh.material.forEach(m => m.dispose())
      scene.environment?.dispose()
      renderer.dispose()
      host.replaceChildren()
    }
  }
}

export default function ModelViewer(props: Props) {
  const host = useRef<HTMLDivElement>(null)
  const instance = useRef<ReturnType<typeof createViewer> | null>(null)
  const latest = useRef(props)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  useEffect(() => {
    latest.current = props
    instance.current?.update(props)
  }, [props])
  useEffect(() => {
    const abort = new AbortController()
    setStatus('loading')
    load(props.src, abort.signal).then(model => {
      if (abort.signal.aborted) return
      latest.current.onGeometry?.({
        dimensions: model.box.getSize(new THREE.Vector3()).toArray(),
        triangles: model.mesh.geometry.getAttribute('position').count / 3,
      })
      instance.current = createViewer(host.current!, model, latest.current)
      instance.current.update(latest.current)
      latest.current.onInteractive?.(true)
      setStatus('ready')
    }).catch(() => {
      if (!abort.signal.aborted) setStatus('error')
    })
    return () => {
      abort.abort()
      instance.current?.dispose()
      instance.current = null
      latest.current.onInteractive?.(false)
    }
  }, [props.src])
  return <>
    <div ref={host} className="cad-viewport" aria-label="三维模型，拖动旋转，滚轮缩放，点选零件" />
    {status === 'loading' && <div className="cad-message" role="status">正在加载三维模型…</div>}
    {status === 'error' && <div className="cad-message cad-static" role="status">
      {props.src ? '无法预览模型，请检查 STL 或启用 WebGL 2' : <>
        <img src="/models/bearing.png" alt="轴承座总成静态图" />
        当前为静态预览，请检查模型文件或启用 WebGL 2
      </>}
    </div>}
  </>
}
