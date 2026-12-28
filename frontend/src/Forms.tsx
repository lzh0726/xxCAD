import {useEffect, useState, type FormEvent} from 'react'
import {CloudUpload, LoaderCircle, X} from 'lucide-react'
import {actions, errorText, modules, request, sizeLabel, type Action, type Task} from './api'
import {FileIcon, Modal, ModuleIcon} from './common'

const accepted = '.step,.stp,.stl,.dxf,.pdf,.png,.jpg,.jpeg'
function Upload({file, select}: {file?: File, select: (file?: File) => void}) {
  const [dragging, setDragging] = useState(false)
  const [preview, setPreview] = useState('')
  useEffect(() => {
    if (!file || !['image/jpeg','image/png'].includes(file.type)) return setPreview('')
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  if (file) return <div className="file-row picked">
    {preview ? <img src={preview} alt="图纸预览"/> : <FileIcon name={file.name}/>}
    <div><b>{file.name}</b><small>{sizeLabel(file.size)}</small></div>
    <button type="button" className="icon-button" onClick={() => select()} aria-label="移除文件"><X size={17}/></button>
  </div>
  return <label className={'upload' + (dragging ? ' dragging' : '')}
    onDragOver={e => {e.preventDefault(); setDragging(true)}} onDragLeave={() => setDragging(false)}
    onDrop={e => {e.preventDefault(); setDragging(false); select(e.dataTransfer.files[0])}}>
    <input type="file" accept={accepted} onChange={e => select(e.target.files?.[0])}/>
    <CloudUpload size={25}/><span>拖放文件到这里，或 <b>浏览文件</b></span>
    <small>STEP、STL、DXF、PDF、PNG、JPG · 单文件最大 20 MB</small>
  </label>
}

export type FormMode = 'new' | Action
export function TaskForm({mode, task, demo, onSave, close}: {
  mode: FormMode, task?: Task, demo: boolean, onSave: (task: Task) => void, close: () => void
}) {
  const [file, setFile] = useState<File>()
  const [name, setName] = useState('')
  const [module, setModule] = useState<keyof typeof modules>('M04')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const title = mode === 'new' ? '新建任务' : actions[mode]
  const selectFile = (f?: File) => {
    if (f && (f.size > 20*1024*1024 || !f.size)) return setError('文件为空或超过 20 MB')
    if (f && !accepted.split(',').some(ext => f.name.toLowerCase().endsWith(ext))) return setError('请选择支持的工程文件格式')
    setError('')
    setFile(f)
    if (f && !name.trim()) setName(f.name.replace(/\.[^.]+$/, '').slice(0,80))
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const prompt = String(data.get('prompt') ?? '').trim()
    const comment = String(data.get('comment') ?? '').trim()
    if (mode === 'new' && !name.trim()) return setError('请填写任务名称')
    if (mode === 'reject' && !comment) return setError('请填写退回原因')
    if ((mode === 'new' || mode === 'revise') && !prompt) return setError('请填写任务要求')
    setBusy(true)
    setError('')
    try {
      if (mode === 'new') {
        data.set('name', name.trim())
        data.set('prompt', prompt)
        data.set('module', module)
        if (file) data.set('file', file)
        onSave(await request<Task>('/tasks', 'POST', data))
      } else if (task) {
        const body = mode === 'revise' ? {prompt} : {comment}
        onSave(await request<Task>('/tasks/' + task.id + '/' + mode, 'POST', {...body, version: task.version}))
      }
    } catch (err) {
      setError(errorText(err))
      setBusy(false)
    }
  }
  return <Modal title={title} close={() => !busy && close()}>
    <form className="stack" onSubmit={submit}>
      {mode === 'new' ? <>
        <div className="field">任务类型
          <div className="module-grid">{(Object.keys(modules) as (keyof typeof modules)[]).map(key =>
            <button key={key} type="button" aria-pressed={key === module} onClick={() => setModule(key)}>
              <ModuleIcon id={key}/>{modules[key]}
            </button>)}</div>
        </div>
        <div className="form-row">
          <label className="field">任务名称<input placeholder="例如，轴承座总成" value={name} onChange={e => setName(e.target.value)} maxLength={80} required/></label>
          <label className="field">长度单位<select name="unit"><option>mm</option><option>cm</option><option>in</option></select></label>
        </div>
        <div className="field">工程文件（可选）<Upload file={file} select={selectFile}/></div>
      </> : task && <div className="task-summary"><ModuleIcon id={task.module}/><div><b>{task.name}</b>
        <small>{task.id} · V{task.version} · {modules[task.module]}</small></div></div>}
      {(mode === 'new' || mode === 'revise') && <label className="field">
        {mode === 'new' ? '任务要求' : '修改要求'}
        <textarea rows={3} required maxLength={4000} name="prompt" defaultValue={mode === 'revise' ? task?.prompt : ''}
          placeholder="描述预期结果、关键尺寸和需要校核的内容…"/>
      </label>}
      {(mode === 'reject' || mode === 'approve') && <label className="field">
        {mode === 'reject' ? '退回原因' : '审批意见（可选）'}
        <textarea rows={3} maxLength={1000} name="comment" required={mode === 'reject'}
          placeholder={mode === 'reject' ? '请说明需要修改的内容…' : '填写核对结果或补充说明…'}/>
      </label>}
      {mode === 'cancel' && <p>取消后将停止此任务的后续处理，已登记的文件与记录会保留。</p>}
      {mode === 'retry' && <p>使用原任务要求重新提交，执行记录可在任务进度中查看。</p>}
      {demo && ['new','approve','revise','retry'].includes(mode) && <p className="note">本地联调模式仅验证任务流程和文件读写。可上传 STL 预览原模型，未接入真实建模服务。</p>}
      {error && <div className="error" role="alert">{error}</div>}
      <div className="buttons">
        <button className="btn" type="button" disabled={busy} onClick={close}>取消</button>
        <button className="btn primary" disabled={busy}>{busy && <LoaderCircle className="spin" size={16}/>}{mode === 'new' ? '提交任务' : '确认' + title}</button>
      </div>
    </form>
  </Modal>
}
