const API_KEY_STORAGE = 'impetus_api_key'

export function getApiKey(): string {
  if (typeof window !== 'undefined') {
    const stored = window.localStorage.getItem(API_KEY_STORAGE)
    if (stored) {
      return stored
    }
  }
  return import.meta.env.VITE_IMPETUS_API_KEY || ''
}

export function setApiKey(key: string): void {
  if (typeof window === 'undefined') {
    return
  }
  const trimmed = key.trim()
  if (trimmed) {
    window.localStorage.setItem(API_KEY_STORAGE, trimmed)
  } else {
    window.localStorage.removeItem(API_KEY_STORAGE)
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
