import { useEffect, useState } from 'react'
import { io, Socket } from 'socket.io-client'
import { HardwareMonitor } from './components/HardwareMonitor'
import { ModelManager } from './components/ModelManager'
import { ModelBrowser } from './components/ModelBrowser'
import { PerformanceMetrics } from './components/PerformanceMetrics'
import { DocumentUpload } from './components/DocumentUpload'
import { ChatInterface } from './components/ChatInterface'
import { Header } from './components/Header'
import { API_KEY_CHANGED_EVENT, getApiKey } from './api'
import './App.css'

interface AppState {
  connected: boolean
  hardwareInfo: any
  metrics: any
  loadedModels: string[]
  notification: {
    message: string
    type: 'info' | 'warning' | 'error'
  } | null
}

function App() {
  const [socket, setSocket] = useState<Socket | null>(null)
  const [state, setState] = useState<AppState>({
    connected: false,
    hardwareInfo: null,
    metrics: null,
    loadedModels: [],
    notification: null
  })

  useEffect(() => {
    let activeSocket: Socket | null = null

    const attach = (newSocket: Socket) => {
      newSocket.on('connect', () => {
        console.log('Connected to server')
        setState(prev => ({ ...prev, connected: true }))
        newSocket.emit('subscribe', { room: 'metrics' })
        newSocket.emit('subscribe', { room: 'hardware' })
        newSocket.emit('subscribe', { room: 'models' })
      })

      newSocket.on('disconnect', () => {
        console.log('Disconnected from server')
        setState(prev => ({ ...prev, connected: false }))
      })

      newSocket.on('connect_error', (error) => {
        console.warn('Socket connection rejected:', error.message)
        setState(prev => ({ ...prev, connected: false }))
      })

      newSocket.on('hardware_info', (data) => {
        setState(prev => ({ ...prev, hardwareInfo: data }))
      })

      newSocket.on('metrics_update', (data) => {
        setState(prev => ({ ...prev, metrics: data }))
      })

      newSocket.on('models_update', (data) => {
        setState(prev => ({ ...prev, loadedModels: data.loaded_models }))
      })

      newSocket.on('thermal_warning', (data) => {
        console.warn('Thermal warning:', data)
        setState(prev => ({
          ...prev,
          notification: {
            message: `Thermal Warning: ${data.message || 'System temperature is high'}`,
            type: 'warning'
          }
        }))
        setTimeout(() => {
          setState(prev => ({ ...prev, notification: null }))
        }, 5000)
      })
    }

    const openSocket = () => {
      activeSocket?.close()
      const token = getApiKey()
      const newSocket = io('/', {
        transports: ['websocket', 'polling'],
        auth: { token },
        extraHeaders: token ? { Authorization: `Bearer ${token}` } : {},
      })
      attach(newSocket)
      activeSocket = newSocket
      setSocket(newSocket)
    }

    openSocket()
    window.addEventListener(API_KEY_CHANGED_EVENT, openSocket)

    return () => {
      window.removeEventListener(API_KEY_CHANGED_EVENT, openSocket)
      activeSocket?.close()
    }
  }, [])

  return (
    <div className="app">
      <Header connected={state.connected} />

      {state.notification && (
        <div className={`notification notification-${state.notification.type}`}>
          {state.notification.message}
          <button
            className="notification-close"
            onClick={() => setState(prev => ({ ...prev, notification: null }))}
          >
            ×
          </button>
        </div>
      )}

      <div className="dashboard">
        <div className="dashboard-grid">
          <div className="card">
            <HardwareMonitor 
              hardwareInfo={state.hardwareInfo}
              socket={socket}
            />
          </div>
          
          <div className="card">
            <PerformanceMetrics 
              metrics={state.metrics}
            />
          </div>
          
          <div className="card full-width">
            <ModelManager 
              loadedModels={state.loadedModels}
              socket={socket}
            />
          </div>
          
          <div className="card full-width">
            <ModelBrowser
              socket={socket}
            />
          </div>

          <div className="card full-width">
            <DocumentUpload />
          </div>

          <div className="card full-width">
            <ChatInterface
              loadedModels={state.loadedModels}
              socket={socket}
            />
          </div>
        </div>
      </div>
    </div>
  )
}

export default App