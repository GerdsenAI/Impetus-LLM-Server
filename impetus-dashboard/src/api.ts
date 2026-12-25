const API_KEY_STORAGE = 'impetus_api_key'
export const API_KEY_CHANGED_EVENT = 'impetus-api-key-changed'

let memoryKey = ''

function readSessionKey(): string {
  if (typeof window === 'undefined') {
    return ''
  }
  try {
    return window.sessionStorage.getItem(API_KEY_STORAGE) || ''
  } catch {
    return ''
  }
}

export function getApiKey(): string {
  const stored = readSessionKey()
  if (stored) {
    return stored
  }
  if (memoryKey) {
    return memoryKey
  }
  if (import.meta.env.DEV) {
    return import.meta.env.VITE_IMPETUS_API_KEY || ''
  }
  return ''
}

export function setApiKey(key: string, options?: { notify?: boolean }): void {
  if (typeof window === 'undefined') {
    return
  }
  const trimmed = key.trim()
  memoryKey = trimmed
  try {
    if (trimmed) {
      window.sessionStorage.setItem(API_KEY_STORAGE, trimmed)
    } else {
      window.sessionStorage.removeItem(API_KEY_STORAGE)
    }
  } catch {
    // Private mode / quota: keep memoryKey so REST and Socket.IO still authenticate.
  }
  if (options?.notify !== false) {
    window.dispatchEvent(new Event(API_KEY_CHANGED_EVENT))
  }
}

export function apiHeaders(extra?: HeadersInit): HeadersInit {
  const headers = new Headers(extra)
  const key = getApiKey()
  if (key && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${key}`)
  }
  return headers
}

export function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers)
  const key = getApiKey()
  if (key && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${key}`)
  }
  return fetch(input, { ...init, headers })
}
