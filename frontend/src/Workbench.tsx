import {lazy, Suspense, useEffect, useRef, useState} from 'react'
import {ArrowRight, Box, Check, Download, File, FileBox, FileClock, Hourglass, LoaderCircle, Maximize2, Minimize2, Plus, RotateCcw, Ruler, Scan, Undo2, X, ZoomIn, ZoomOut} from 'lucide-react'
import {dateLabel, modules, sizeLabel, type Action, type Task, type TaskFile} from './api'
import {FileIcon, Menu, Modal, StatusPill, Versions} from './common'
import type {FormMode} from './Forms'

const ModelViewer = lazy(() => import('./ModelViewer'))
const views = {iso: '等轴测', front: '正视图', top: '俯视图', right: '右视图'}
type View = keyof typeof views
type Geometry = {dimensions: [number,number,number], triangles: number}
const parts = ['轴承座体','外圈','密封圈','内圈','安装螺栓']
const measures = [['外形尺寸','180 × 64 × 112'],['轴孔直径','Ø50'],['轴心高度','62'],['安装孔径','Ø14'],['安装孔距','140']]

export function FileRow({file}: {file: TaskFile}) {
  return <div className="file-row">
    <FileIcon name={file.name}/><div><b>{file.name}</b><small>{file.kind === 'input' ? '输入文件' : '输出文件'} · {sizeLabel(file.size)}</small></div>
    <a className="icon-button" aria-label={'下载 ' + file.name} title="下载" download={file.name} href={file.url}><Download size={16}/></a>
  </div>
}

function Progress({task, version, readonly, action}: {task: Task, version: number, readonly: boolean, action: (mode: Action) => void}) {
  const current = version === task.version
  const [log, setLog] = useState(false)
  const events = task.events.filter(e => e.version === version)
  const last = events.at(-1)
  const status = current ? task.status : last?.status
  const review = status === 'review'
  const complete = status === 'completed'
  const stopped = ['failed','cancelled','rejected','interrupted'].includes(status ?? '')
  const rows = events.slice(-5)
  return <>
    <div className="progress-body">
      <div className="row between">
        <h3>{modules[task.module]}<span className="module-code">{task.module}</span></h3>
        {status && <StatusPill status={status}/>}
      </div>
      <p className="prompt">{current ? task.prompt : events.find(e => e.status === 'queued')?.detail}</p>
      {current && <div className="bar-row"><div className="bar"><div style={{width:task.progress+'%'}} className={status}/></div><b>{task.progress}%</b></div>}
      <ol className="timeline">
        {rows.map((e,i) => {
          const done = i < rows.length - 1 || complete
          return <li key={e.id} className={done ? 'done' : stopped ? 'halt' : 'active'}>
            <span className="node">{done ? <Check size={12} strokeWidth={3}/> : stopped ? <X size={12}/> : null}</span>
            <button title={e.detail} onClick={() => setLog(true)}>{e.stage}</button>
            <time title={dateLabel(e.at)}>{dateLabel(e.at,true)}</time>
          </li>
        })}
        {current && review && <li className="future"><span className="node"/>结果导出</li>}
      </ol>
      {stopped && <p className="note">{last?.detail}</p>}
    </div>
    <div className="panel-actions">
      {!current || readonly ? <button className="btn" onClick={() => setLog(true)}><FileClock size={16}/>只读版本 · 历史记录</button>
      : review ? <>
        <button className="btn" onClick={() => action('reject')}><Undo2 size={16}/>退回</button>
        <button className="btn primary" onClick={() => action('approve')}><Check size={17}/>通过审批</button>
      </> : complete || status === 'rejected' ?
        <button className="btn primary" onClick={() => action('revise')}><Plus size={17}/>新建版本</button>
        : stopped ? <button className="btn" onClick={() => action('retry')}><RotateCcw size={16}/>重新执行</button>
        : <button className="btn" onClick={() => action('cancel')}>取消任务</button>}
    </div>
    {log && <Modal close={() => setLog(false)} title={'执行记录 · V' + version}>
      <div className="records">{events.map(e =>
        <div key={e.id}><b>{e.stage}</b><small>{dateLabel(e.at)}</small><p>{e.detail}</p></div>)}</div>
    </Modal>}
  </>
}

export function Workbench({task, readonly, action}: {task: Task, readonly: boolean, action: (mode: FormMode) => void}) {
  const [version, setVersion] = useState(task.version)
  const [tab, setTab] = useState('任务进度')
  const [full, setFull] = useState(false)
  const [view, setView] = useState<View>('iso')
  const [wire, setWire] = useState(false)
  const [dims, setDims] = useState(true)
  const [zoom, setZoom] = useState(1)
  const [reset, setReset] = useState(0)
  const [part, setPart] = useState<string | null>(null)
  const [geometry, setGeometry] = useState<Geometry>()
  const [interactive, setInteractive] = useState(false)
  const viewport = useRef<HTMLDivElement>(null)
  const files = task.files.filter(f => f.version === version || f.kind === 'input')
  const downloads = files.filter(f => f.kind === 'output')
  const stl = [...downloads,...files].find(f => /\.stl$/i.test(f.name))
  const sample = task.demo && task.sample && version === 2 && stl?.name === 'bearing.stl'
  const previewModel = !sample && stl
  const image = sample ? undefined : files.find(f => /\.(jpg|jpeg|png)$/i.test(f.name))
  const current = version === task.version
  const components = sample ? parts : ['模型实体']
  const select = (value: string | null) => {
    setPart(value)
    if (value) setTab('模型参数')
    if (window.opener) window.opener.postMessage({
      channel:'I03',type:'selection',taskId:task.id,version,value
    },location.origin)
  }
  const fit = (v: View) => {setView(v); setZoom(1); setReset(prev => prev+1)}
  useEffect(() => {
    if (!full) return
    viewport.current?.focus()
    const close = (e: KeyboardEvent) => { if (e.key === 'Escape') setFull(false) }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  },[full])
  // I03 only accepts typed view commands from the same-origin M05 host.
  useEffect(() => {
    function receive(e: MessageEvent) {
      const c = e.data
      if (e.origin !== location.origin || !e.source ||
          (e.source !== window.opener && e.source !== window.parent) ||
          c?.channel !== 'I03' || c.taskId !== task.id || c.version !== version ||
          typeof c.requestId !== 'string' || c.type !== 'command') return
      let ok = interactive
      if (ok && c.action === 'view' && typeof c.value === 'string' && Object.hasOwn(views,c.value)) fit(c.value as View)
      else if (ok && c.action === 'dimensions' && typeof c.value === 'boolean') setDims(c.value)
      else if (ok && c.action === 'select' && (c.value === null || components.includes(c.value))) select(c.value)
      else if (c.action === 'parameters' && (sample || geometry)) { setTab('模型参数'); ok = true }
      else ok = false
      e.source.postMessage({channel:'I03',type:'result',requestId:c.requestId,taskId:task.id,version,ok,
        parameters: ok && c.action === 'parameters' ? {unit:task.unit,geometry,
          design:sample ? Object.fromEntries(measures) : undefined} : undefined}, {targetOrigin:e.origin})
    }
    window.addEventListener('message',receive)
    return () => window.removeEventListener('message',receive)
  },[interactive,sample,task.id,task.unit,version,geometry])

  return <div className="workspace">
    <div className={'viewport card' + (full ? ' full' : '')} ref={viewport} tabIndex={-1}>
      <div className="scene" key={version}>
        {previewModel ? <Suspense fallback={<div className="empty"><LoaderCircle className="spin"/>正在加载模型</div>}>
          <ModelViewer src={previewModel.url} view={view} zoom={zoom} unit={task.unit} resetKey={reset}
            dimensions={dims} wireframe={wire} onSelect={select} selected={part} onGeometry={setGeometry}
            onInteractive={setInteractive}/>
        </Suspense>
        : image ? <img className="drawing" src={image.url} alt="输入图纸"/>
        : <div className="empty">
          {current && ['running','queued'].includes(task.status) ? <><Hourglass/>等待模型文件</>
          : <>
            {sample ? '暂不显示模型预览' : <><FileBox/>此版本暂无可预览的模型</>}
            {files.length > 0 && <button className="text-btn" onClick={() => {setFull(false);setTab('任务文件')}}>查看任务文件 <ArrowRight size={14}/></button>}
          </>}
        </div>}
      </div>
      <div className="scene-top">
        <div className="scene-heading">
          <div className="row"><h2 title={task.name}>{task.name}</h2><Versions task={task} version={version}
            select={v => {if(v !== version) setGeometry(undefined);setVersion(v);select(null);fit('iso');setTab('任务进度')}}/></div>
          <div className="scene-meta"><span>{task.id}</span><i/>{sample ? '样例任务' : stl?.kind === 'input' ? '输入模型' : image && !stl ? '输入图纸' : task.demo ? '联调样例' : '工程任务'}</div>
        </div>
        <div className="row">
          {downloads.length > 0 && <Menu className="export" label="导出文件" trigger={<><Download size={16}/><span>导出</span></>}>
            {downloads.map(f => <a key={f.id} href={f.url} download={f.name}><File size={15}/>{f.name}</a>)}
          </Menu>}
          {(!sample || full) && <button className="glass icon-button" onClick={() => setFull(!full)} title={full ? '退出全屏' : '全屏查看'} aria-label={full ? '退出全屏' : '全屏查看'}>
            {full ? <Minimize2 size={17}/> : <Maximize2 size={17}/>}</button>}
        </div>
      </div>
      {previewModel && interactive && <div className="toolbar">
        <Menu label="切换视角" className="view-menu" trigger={<><Box size={17}/><span>{views[view]}</span></>}>
          {(Object.keys(views) as View[]).map(key => <button key={key} onClick={() => fit(key)}>{views[key]}{view === key && <Check size={15}/>}</button>)}
        </Menu><i/>
        <button aria-label="放大" title="放大" onClick={() => setZoom(z => Math.min(z*1.2,10))}><ZoomIn/></button>
        <button aria-label="缩小" title="缩小" onClick={() => setZoom(z => Math.max(z/1.2,.1))}><ZoomOut/></button>
        <button aria-label="重置视角" title="重置视角" onClick={() => fit('iso')}><Scan/></button><i/>
        <button aria-label="线框模式" title="线框模式" aria-pressed={wire} onClick={() => setWire(!wire)}><Box strokeDasharray={wire ? '' : '3 2'}/></button>
        <button aria-label="尺寸标注" title="尺寸标注" aria-pressed={dims} onClick={() => setDims(!dims)}><Ruler/></button>
      </div>}
      {previewModel && <span className="unit">单位 · {task.unit}</span>}
    </div>
    <aside className="card panel">
      <div className="tabs">{['任务进度','模型参数','任务文件'].map(label =>
        <button key={label} aria-pressed={tab === label} onClick={() => setTab(label)}>{label}</button>)}</div>
      {tab === '任务进度' && <Progress task={task} version={version} readonly={readonly} action={action}/>}
      {tab === '模型参数' && <div className="panel-info">
        {sample || geometry ? <>
          <div className="row between"><h3>{sample ? '设计尺寸' : 'STL 几何信息'}</h3><small>单位 {task.unit}</small></div>
          {sample ? <dl>{measures.map(([key,val]) => <div key={key}><dt>{key}</dt><dd>{val}</dd></div>)}</dl>
          : geometry && <dl>
            {geometry.dimensions.map((v,i) => <div key={i}><dt>{'XYZ'[i]} 轴包围盒长度</dt><dd>{Number(v.toPrecision(6))}</dd></div>)}
            <div><dt>三角面数</dt><dd>{geometry.triangles.toLocaleString()}</dd></div>
          </dl>}
          {interactive && <><h3>选择构件</h3>
          <div className="part-list">{components.map(p => <button key={p} aria-pressed={part === p} onClick={() => select(p === part ? null : p)}>{p}</button>)}</div></>}
          {!sample && <small>长度取自网格包围盒，单位沿用任务设置。</small>}
        </> : <><h3>任务信息</h3><dl>
          <div><dt>任务类型</dt><dd>{modules[task.module]}</dd></div>
          <div><dt>长度单位</dt><dd>{task.unit}</dd></div>
          <div><dt>预览文件</dt><dd>{stl?.name || image?.name || '无'}</dd></div>
        </dl><p className="note">当前版本没有已登记的设计尺寸。STL 预览使用任务设定的长度单位。</p></>}
      </div>}
      {tab === '任务文件' && <div className="panel-info">
        <h3>工程文件 · {files.length}</h3>
        {!files.length && <p className="note">此版本尚无输入或输出文件。</p>}
        {files.map(f => <FileRow key={f.id} file={f}/>)}
      </div>}
    </aside>
  </div>
}

