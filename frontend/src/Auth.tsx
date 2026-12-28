import {useEffect, useState, type FormEvent} from 'react'
import {ArrowRight, Eye, EyeOff, KeyRound, LoaderCircle, LockKeyhole, UserRound} from 'lucide-react'
import {errorText, request, type Session} from './api'
import {Brand} from './common'
import './auth.css'

function PasswordField({name, label, hint, creating}: {name:string, label:string, hint:string, creating:boolean}) {
  const [visible, setVisible] = useState(false)
  return <div className="auth-field">
    <label htmlFor={name}>{label}</label>
    <div className="auth-input">
      {name === 'invite_code' ? <KeyRound size={18}/> : <LockKeyhole size={18}/>}
      <input id={name} name={name} type={visible ? 'text' : 'password'} placeholder={hint} required
        autoComplete={name === 'invite_code' ? 'off' : creating ? 'new-password' : 'current-password'}/>
      <button type="button" aria-label={(visible ? '隐藏' : '显示') + label} aria-pressed={visible}
        onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={18}/> : <Eye size={18}/>}</button>
    </div>
  </div>
}

export function Login({onLogin}: {onLogin: (session: Session) => void}) {
  const [creating, setCreating] = useState(location.hash === '#register')
  const [invite, setInvite] = useState<boolean>()
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    document.title = (creating ? '注册账号' : '账号登录') + ' · xxCAD'
  }, [creating])
  useEffect(() => {
    if (!creating) return
    let active = true
    request<{invite_required:boolean}>('/auth/config')
      .then(config => {if (active) setInvite(config.invite_required)})
      .catch(err => {if (active) setError(errorText(err))})
    return () => {active = false}
  }, [creating])
  function switchMode() {
    setError('')
    setInvite(undefined)
    if (!location.hash || location.hash === '#register') {
      history.replaceState(null, '', creating ? location.pathname : '#register')
    }
    setCreating(!creating)
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy || (creating && invite === undefined)) return
    const form = new FormData(e.currentTarget)
    const username = name.trim()
    const password = String(form.get('password'))
    if (!/^[\u3400-\u4dbf\u4e00-\u9fffA-Za-z0-9_-]{2,24}$/.test(username))
      return setError('账号需为 2–24 位，仅支持中文、字母、数字、下划线和短横线')
    if (!password.trim() || [...password].length < 8 || [...password].length > 128)
      return setError('密码需为 8–128 个字符，不能全部为空格')
    if (creating && form.get('confirm') !== password) return setError('两次输入的密码不一致')
    setError('')
    setBusy(true)
    const body = {username, password, invite_code: creating && invite ? form.get('invite_code') : undefined}
    try {
      const session = await request<Session>(creating ? '/register' : '/session', 'POST', body)
      if (location.hash === '#register') history.replaceState(null, '', location.pathname)
      onLogin(session)
    } catch (err) {setError(errorText(err));setBusy(false)}
  }
  return <main className="auth-shell">
    <div className="auth-main">
      <Brand/>
      <form key={creating ? 'register' : 'login'} className="auth-form" onSubmit={submit}>
        <h1>{creating ? '创建账号' : '欢迎回来'}</h1>
        <p>{creating ? '注册后即可进入工程工作台' : '登录 xxCAD 工程工作台'}</p>
        <div className="auth-field">
          <label htmlFor="username">账号</label>
          <div className="auth-input">
            <UserRound size={18}/>
            <input id="username" name="username" placeholder={creating ? '2–24 位中英文、数字、_ 或 -' : '请输入账号'}
              autoComplete="username" autoCapitalize="none" spellCheck={false} required value={name} maxLength={24}
              onChange={e => setName(e.target.value)}/>
          </div>
        </div>
        <PasswordField name="password" label="密码" hint={creating ? '设置 8–128 位密码' : '请输入密码'} creating={creating}/>
        {creating && <PasswordField name="confirm" label="确认密码" hint="再次输入密码" creating/>}
        {creating && invite && <PasswordField name="invite_code" label="注册邀请码" hint="输入管理员提供的邀请码" creating/>}
        {error && <div role="alert" className="error">{error}</div>}
        <button type="submit" className="btn primary auth-submit" disabled={busy || (creating && invite === undefined)}>
          {creating ? '注册并进入' : '登录'}{busy ? <LoaderCircle size={17} className="spin"/> : <ArrowRight size={17}/>}
        </button>
        <div className="auth-switch">{creating ? '已有账号？' : '还没有账号？'}
          <button type="button" onClick={switchMode} disabled={busy}>{creating ? '返回登录' : '注册账号'}</button>
        </div>
      </form>
    </div>
  </main>
}
