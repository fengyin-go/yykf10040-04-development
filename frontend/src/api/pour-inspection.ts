/** 浇筑送检核销工作台的接口封装：所有路径对应 backend/app/routers/pour_inspection.py。 */
import { request } from './client'

export type JsonRecord = Record<string, any>

async function call<T = JsonRecord>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const text = await response.text()
  const data: any = text ? JSON.parse(text) : {}
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `接口返回 ${response.status}`
    throw new Error(detail)
  }
  return data as T
}

function post<T = JsonRecord>(path: string, body: unknown = {}): Promise<T> {
  return call<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

function get<T = JsonRecord>(path: string, query?: Record<string, string | number>): Promise<T> {
  let suffix = ''
  if (query) {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(query)) params.set(key, String(value))
    suffix = `?${params.toString()}`
  }
  return call<T>(`${path}${suffix}`)
}

export const piApi = {
  meta: () => get('/api/pour-inspection/meta'),
  rule: (volume: string | number) => get('/api/pour-inspection/rule', { volume }),
  overview: () => get('/api/pour-inspection/overview'),
  pourDetail: (pourId: number) => get(`/api/pour-inspection/pours/${pourId}`),
  createPour: (body: JsonRecord) => post('/api/pour-inspection/pours', body),
  correctPour: (pourId: number, body: JsonRecord) =>
    post(`/api/pour-inspection/pours/${pourId}/correct`, body),
  createBlock: (body: JsonRecord) => post('/api/pour-inspection/blocks', body),
  receiveBlock: (blockId: number, actor = '试验室接收员') =>
    post(`/api/pour-inspection/blocks/${blockId}/receive`, { actor }),
  issueBlock: (blockId: number, body: JsonRecord) =>
    post(`/api/pour-inspection/blocks/${blockId}/issue`, body),
  supplement: (pourId: number, body: JsonRecord) =>
    post(`/api/pour-inspection/pours/${pourId}/supplements`, body),
  claimRequest: (requestId: number, body: JsonRecord = {}) =>
    post(`/api/pour-inspection/requests/${requestId}/claim`, body),
  assessQuota: (body: JsonRecord) => post('/api/pour-inspection/quota/assess', body),
  claimQuota: (body: JsonRecord) => post('/api/pour-inspection/quota/claim', body),
  deliver: (pourId: number, actor = '施工员交接') =>
    post(`/api/pour-inspection/pours/${pourId}/deliver`, { actor }),
}
