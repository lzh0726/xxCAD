import {useCallback, useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Box, CheckCircle2, ClipboardCheck, FileClock, FolderOpen, LayoutGrid, ListChecks, LoaderCircle, LogOut, Plus, RotateCw, X} from 'lucide-react'
import {errorText, request, type Session, type Task} from './api'
import {Brand, Menu} from './common'
import {TaskForm, type FormMode} from './Forms'
import {Login} from './Auth'
import {TaskList, Files, AuditList} from './Lists'
import {Workbench} from './Workbench'
import './style.css'

const nav = [
  {key:'workbench', label:'工作台', icon:LayoutGrid},
  {key:'tasks', label:'任务中心', icon:ListChecks},
  {key:'reviews', label:'审批中心', icon:ClipboardCheck},
  {key:'files', label:'工程文件', icon:FolderOpen},
]
const titles = {workbench:'工程工作台', tasks:'任务中心', reviews:'审批中心', files:'工程文件', audit:'审计日志'}
function route() {
  const [key,id] = location.hash.slice(1).split('/')
  return {page: (Object.hasOwn(titles,key) ? key : 'workbench') as keyof typeof titles,id}
}

function Dashboard({user, logout}: {user: Session, logout: () => void}) {
  const [{page,id}, setRoute] = useState(route)
  const [tasks, setTasks] = useState<Task[]>()
  const [online, setOnline] = useState(false)
  const [error, setError] = useState('')
  const [form, setForm] = useState<{mode: FormMode, task?: Task}>()
  const [notice, setNotice] = useState('')
  const revision = useRef(0)
  const load = useCallback(async () => {
    const seq = ++revision.current
    try {
      const result = await request<Task[]>('/tasks')
      if (seq === revision.current) {setTasks(result);setError('')}
    } catch (err) { if (seq === revision.current) setError(errorText(err)) }
  },[])
  useEffect(() => {
    let refresh = 0
    const events = new EventSource('/api/events')
    const onRoute = () => {setRoute(route());setForm(undefined);window.scrollTo(0,0)}
    const refreshSoon = () => {
      if (!refresh) refresh = window.setTimeout(() => { refresh = 0; void load() },100)
    }
    void load()
    events.onmessage = refreshSoon
    events.onopen = () => {setOnline(true);refreshSoon()}
    events.onerror = () => {setOnline(false); refreshSoon()}
    window.addEventListener('hashchange', onRoute)
    return () => {events.close();clearTimeout(refresh);window.removeEventListener('hashchange',onRoute)}
  },[load])
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''),2800)
    return () => clearTimeout(timer)
  },[notice])
  useEffect(() => {document.title = titles[page] + ' · xxCAD'},[page])
  const lastTask = 'lastTask:' + user.username
  const selectedId = id || sessionStorage.getItem(lastTask)
  const active = tasks?.find(t => t.id === selectedId) ?? (!id ? tasks?.[0] : undefined)
  useEffect(() => {
    if (active && page === 'workbench') sessionStorage.setItem(lastTask,active.id)
  },[page,active,lastTask])
  const count = tasks?.filter(t => t.status === 'review').length || 0
  function saved(task: Task) {
    revision.current++
    setTasks(old => [task,...(old ?? []).filter(t => t.id !== task.id)])
    setForm(undefined)
    setNotice(form?.mode === 'new' ? '任务已提交 · ' + task.id : '任务已更新 · ' + task.id)
    location.hash = 'workbench/' + task.id
    void load()
  }
  return <>
    <header><div className="shell header-inner">
      <a href="#workbench" className="home" aria-label="xxCAD 工作台"><Brand/></a>
      <nav>{nav.map(({key,label,icon:Icon}) =>
        <a href={'#' + key} key={key} aria-current={key === page ? 'page' : undefined}>
          <Icon size={17}/>{label}{key === 'reviews' && count > 0 && <span className="count">{count}</span>}
        </a>)}</nav>
      <div className="account">
        <span className={'connection ' + (online && !error ? 'ok' : '')} title={user.mode === 'demo' ? '仅运行本地样例流程，未连接 M01' : '已配置 M01 编排接口'}>
          {online && !error ? (user.mode === 'demo' ? '本地联调' : '服务在线') : '正在重连'}</span>
        <i/>
        <a className={'icon-button' + (page === 'audit' ? ' chosen' : '')} title="审计日志" aria-label="审计日志" href="#audit"><FileClock size={19}/></a>
        <Menu label="用户菜单" className="user-menu" trigger={<><span className="avatar">{user.name.slice(0,1)}</span><b>{user.name}</b></>}>
          <a href="#audit"><FileClock size={16}/>审计日志</a>
          <button onClick={async () => {try {await request('/session','DELETE'); logout()} catch(err){setError(errorText(err))}}}><LogOut size={16}/>退出登录</button>
        </Menu>
      </div>
    </div></header>
    <main className="shell main">
      <div className="page-head"><h1>{titles[page]}</h1>
        <button className="btn primary add" onClick={() => setForm({mode:'new'})}><Plus size={18}/>新建任务</button>
      </div>
      {error && <div className="error row">{error}<button className="text-btn" onClick={load}><RotateCw size={15}/>重试</button></div>}
      {!tasks && !error && <div className="empty"><LoaderCircle className="spin"/>正在加载工作台</div>}
      {tasks && (page === 'workbench' ? active ? <>
        <Workbench key={active.id + ':' + active.version} task={active} readonly={active.demo !== (user.mode === 'demo')}
          action={mode => setForm({mode,task:active})}/>
        <TaskList kind="recent" tasks={tasks} selected={active.id}/>
      </> : id ? <div className="card empty first"><Box/><h2>未找到此任务</h2><a href="#tasks" className="btn">返回任务中心</a></div>
      : <div className="card empty first"><Box/><h2>还没有工程任务</h2>新建任务，提交设计要求或上传工程文件。</div>
      : page === 'files' ? <Files tasks={tasks}/>
      : page === 'audit' ? <AuditList tasks={tasks}/>
      : <TaskList key={page} kind={page} tasks={tasks}/>)}
    </main>
    {form && <TaskForm {...form} demo={user.mode === 'demo'} close={() => setForm(undefined)} onSave={saved}/>}
    {notice && <div className="toast" role="status"><CheckCircle2 size={17}/>{notice}<button aria-label="关闭提示" onClick={() => setNotice('')}><X size={15}/></button></div>}
  </>
}

const authUpdates = new BroadcastChannel('xxcad-auth')

function App() {
  const [user, setUser] = useState<Session | null>()
  const [offline, setOffline] = useState(false)
  function signedOut() {
    history.replaceState(null, '', location.pathname)
    setUser(null)
  }
  useEffect(() => {
    const expired = () => signedOut()
    const changed = () => {
      signedOut()
      location.reload()
    }
    const onRestore = (event: PageTransitionEvent) => {if (event.persisted) location.reload()}
    authUpdates.addEventListener('message',changed)
    window.addEventListener('pageshow',onRestore)
    window.addEventListener('session-expired',expired)
    request<Session>('/session').then(setUser).catch(e => {
      if (e instanceof TypeError || e instanceof DOMException) setOffline(true)
      else setUser(null)
    })
    return () => {
      authUpdates.removeEventListener('message',changed)
      window.removeEventListener('session-expired',expired)
      window.removeEventListener('pageshow',onRestore)
    }
  },[])
  if (offline) return <div className="center stack">工作台服务未连接<button className="btn" onClick={() => location.reload()}>重试</button></div>
  if (user === undefined) return <div className="center"><LoaderCircle className="spin"/></div>
  return user
    ? <Dashboard user={user} logout={() => {signedOut();authUpdates.postMessage('logout')}}/>
    : <Login onLogin={session => {setUser(session);authUpdates.postMessage('login')}}/>
}

createRoot(document.getElementById('root')!).render(<App/>)
