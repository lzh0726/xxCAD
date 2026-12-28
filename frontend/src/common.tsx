import {useEffect, useRef, type ReactNode} from 'react'
import {Box, Boxes, Check, ChevronDown, FileImage, FileText, Layers3, PenTool, Settings2, X} from 'lucide-react'
import {modules, statusLabels, type Status, type Task} from './api'

export function Brand() {
  return <div className="brand"><img src="/mark.svg?v=2" alt="" width="32" height="34"/>xx<span>CAD</span></div>
}

export function StatusPill({status}: {status: Status}) {
  return <span className={'status ' + status}>{statusLabels[status]}</span>
}
export function ModuleIcon({id}: {id: keyof typeof modules}) {
  const Icon = {M02: Layers3, M04: Box, M06: PenTool, M07: Settings2, M08: Boxes}[id]
  return <span className={'module-icon ' + id}><Icon size={19}/></span>
}
export function FileIcon({name}: {name: string}) {
  const Icon = /\.(stl|stp|step)$/i.test(name) ? Box : /\.(jpg|jpeg|png)$/i.test(name) ? FileImage : FileText
  return <span className="module-icon"><Icon size={19}/></span>
}
export function Menu({label, trigger, children, className = ''}: {
  label: string, trigger: ReactNode, children: ReactNode, className?: string
}) {
  const ref = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const close = (e: Event) => {
      if (ref.current && !ref.current.contains(e.target as Node)) ref.current.open = false
    }
    document.addEventListener('pointerdown', close)
    document.addEventListener('focusin', close)
    return () => {
      document.removeEventListener('pointerdown', close)
      document.removeEventListener('focusin', close)
    }
  }, [])
  return <details ref={ref} className={'menu ' + className}
    onKeyDown={e => { if (e.key === 'Escape') ref.current!.open = false }}>
    <summary aria-label={label} title={label}>{trigger}<ChevronDown size={14}/></summary>
    <div className="dropdown" onClick={() => { ref.current!.open = false }}>{children}</div>
  </details>
}
export function Versions({task, version, select}: {task: Task, version: number, select: (v: number) => void}) {
  if (task.version === 1) return <span className="v-label">V1</span>
  return <Menu label="切换工程版本" className="version-menu" trigger={'V' + version}>
    {Array.from({length: task.version}, (_, i) => task.version - i).map(v =>
      <button key={v} onClick={() => select(v)}>V{v}{v === task.version ? ' · 当前版本' : ' · 历史版本'}{v === version && <Check size={15}/>}</button>)}
  </Menu>
}
export function Modal({title, close, children}: {title: string, close: () => void, children: ReactNode}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const node = ref.current!
    node.showModal()
    return () => node.close()
  }, [])
  return <dialog ref={ref} aria-label={title} onCancel={e => { e.preventDefault(); close() }}
    onClick={e => {if (e.target === ref.current) close()}}>
    <div className="dialog-inner">
      <div className="dialog-title"><h2>{title}</h2><button className="icon-button" onClick={close} aria-label="关闭"><X size={19}/></button></div>
      {children}
    </div>
  </dialog>
}
