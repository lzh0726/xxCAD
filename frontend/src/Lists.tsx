import {useEffect, useState} from 'react'
import {ArrowRight, ChevronRight, Download, FolderOpen, Search} from 'lucide-react'
import {dateLabel, errorText, modules, request, sizeLabel, statusLabels, type Audit, type Task} from './api'
import {FileIcon, ModuleIcon, StatusPill} from './common'

export function TaskList({tasks, kind, selected}: {tasks: Task[], kind: 'recent' | 'tasks' | 'reviews', selected?: string}) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const recent = kind === 'recent'
  const rows = recent ? tasks.slice(0,5) : tasks.filter(t =>
    (!status || t.status === status) && (kind !== 'reviews' || t.status === 'review') &&
    [t.name,t.id,modules[t.module], t.module].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  return <section className="card list-card">
    <div className="list-head">
      {recent ? <><h2>最近任务</h2><a href="#tasks" className="text-btn">全部任务<ArrowRight size={15}/></a></> : <>
        <label className="search"><Search size={16}/><input type="search" placeholder="搜索名称、编号或类型" value={query} onChange={e => setQuery(e.target.value)}/></label>
        {kind === 'tasks' && <select aria-label="任务状态" value={status} onChange={e => setStatus(e.target.value)}>
          <option value="">全部状态</option>
          {Object.entries(statusLabels).map(([key,label]) => <option value={key} key={key}>{label}</option>)}
        </select>}
      </>}
    </div>
    <div className="table-wrap">
      <table><thead><tr><th>任务名称</th><th>任务编号</th><th>任务类型</th><th>版本</th><th>状态</th><th>更新时间</th><th aria-label="查看任务"/></tr></thead>
        <tbody>{rows.map(t => <tr key={t.id} className="link-row" aria-current={t.id === selected}
          onClick={() => {location.hash = 'workbench/' + t.id; window.scrollTo(0,0)}}>
          <td><a href={'#workbench/' + t.id} className="file-link"><ModuleIcon id={t.module}/><b>{t.name}</b></a></td>
          <td className="id">{t.id}</td><td>{modules[t.module]}</td><td>V{t.version}</td>
          <td><StatusPill status={t.status}/></td><td>{dateLabel(t.updated_at)}</td><td><ChevronRight size={16}/></td>
        </tr>)}</tbody>
      </table>
    </div>
    {!rows.length && <div className="empty"><FolderOpen/>{kind === 'reviews' && !query ? '暂无待审批任务' : '暂无符合条件的任务'}</div>}
  </section>
}

export function Files({tasks}: {tasks: Task[]}) {
  const [query, setQuery] = useState('')
  const files = tasks.flatMap(t => t.files.map(f => ({t,f}))).filter(({t,f}) =>
    [t.id,t.name,f.name].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  return <section className="card list-card">
    <div className="list-head">
      <label className="search"><Search size={16}/><input type="search" placeholder="搜索文件或任务" value={query} onChange={e => setQuery(e.target.value)}/></label>
      <small>{files.length} 个文件</small>
    </div>
    <div className="table-wrap">
      <table><thead><tr><th>文件名称</th><th>所属任务</th><th>版本</th><th>类别</th><th>文件大小</th><th>下载</th></tr></thead>
        <tbody>{files.map(({t,f}) => <tr key={f.id}>
          <td><a className="file-link" href={f.url} download={f.name}><FileIcon name={f.name}/><b>{f.name}</b></a></td>
          <td><a href={'#workbench/' + t.id}>{t.name}</a></td><td>V{f.version}</td><td>{f.kind === 'input' ? '输入' : '输出'}</td>
          <td>{sizeLabel(f.size)}</td><td><a className="icon-button" aria-label={'下载 ' + f.name} href={f.url} download={f.name}><Download size={16}/></a></td>
        </tr>)}</tbody>
      </table>
    </div>
    {!files.length && <div className="empty"><FolderOpen/>暂无文件</div>}
  </section>
}

export function AuditList({tasks}: {tasks: Task[]}) {
  const [rows, setRows] = useState<Audit[]>([])
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    request<Audit[]>('/audit').then(result => {if (live) {setRows(result);setError('')}})
      .catch(err => {if (live) setError(errorText(err))})
    return () => {live = false}
  },[tasks])
  return <section className="card list-card">
    <div className="table-wrap">
      <table><thead><tr><th>操作时间</th><th>操作人</th><th>操作</th><th>关联任务</th><th>记录</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}>
          <td>{dateLabel(r.at)}</td><td>{r.actor}</td><td>{r.action}</td>
          <td>{r.task_id && <a href={'#workbench/' + r.task_id}>{r.task_id}</a>}</td><td className="detail">{r.detail}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {!rows.length && <div className="empty">{error || '暂无记录'}</div>}
  </section>
}
