export const modules = {
  M02: '模态转换', M04: '模型设计', M06: '二维出图', M07: '加工工艺', M08: '工业装配',
}
export const statusLabels = {
  queued: '排队中', running: '进行中', review: '待审批', completed: '已完成',
  rejected: '已退回', cancelled: '已取消', failed: '执行失败', interrupted: '已中断',
}
export type Status = keyof typeof statusLabels
export type Session = {name: string, username: string, mode: 'demo' | 'm01'}
export type TaskFile = {
  id: string, name: string, size: number, version: number, kind: 'input' | 'output', url: string
}
export type TaskEvent = {
  id: number, at: string, stage: string, detail: string, status: Status, version: number
}
export type Task = {
  id: string, name: string, module: keyof typeof modules, prompt: string, unit: string,
  status: Status, progress: number, stage: string, version: number,
  created_at: string, updated_at: string, demo: boolean, sample: boolean, files: TaskFile[], events: TaskEvent[]
}
export type Audit = {id: number, at: string, actor: string, action: string, task_id: string | null, detail: string}
export type Action = 'approve' | 'reject' | 'cancel' | 'retry' | 'revise'
export const actions: Record<Action,string> = {
  approve: '通过审批', reject: '退回修改', cancel: '取消任务', retry: '重新执行', revise: '新建版本'
}

export async function request<T>(path: string, method = 'GET', data?: object): Promise<T> {
  const multipart = data instanceof FormData
  const response = await fetch('/api' + path, {
    method, signal: AbortSignal.timeout(multipart ? 90000 : 15000),
    headers: data && !multipart ? { 'Content-Type': 'application/json' } : {},
    body: multipart ? data : JSON.stringify(data),
  })
  const result = response.status === 204 ? null : await response.json().catch(() => null)
  if (response.status === 401 && path !== '/session') window.dispatchEvent(new Event('session-expired'))
  if (!response.ok) throw new Error(typeof result?.detail === 'string' ? result.detail : '请求失败，请检查输入与服务状态')
  return result
}
export function errorText(error: unknown) {
  if (error instanceof TypeError || error instanceof DOMException) return '服务暂时不可用，请检查连接后重试'
  return error instanceof Error ? error.message : '操作失败，请重试'
}
export const sizeLabel = (size: number) => size < 1024 ? size + ' B'
  : size < 1048576 ? (size / 1024).toFixed(1) + ' KB' : (size / 1048576).toFixed(2) + ' MB'
export function dateLabel(iso: string, timeOnly = false) {
  const date = new Date(iso)
  const time = date.toTimeString().slice(0, timeOnly ? 8 : 5)
  if (timeOnly) return time
  return [date.getFullYear(), String(date.getMonth()+1).padStart(2,'0'), String(date.getDate()).padStart(2,'0')].join('-') + ' ' + time
}
