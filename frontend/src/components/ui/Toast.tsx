import { useEffect } from 'react'

export type ToastVariant = 'success' | 'error' | 'warning' | 'info'

export interface ToastMessage {
  id: number
  variant: ToastVariant
  message: string
}

interface ToastProps {
  toast: ToastMessage | null
  onDismiss: () => void
  autoDismissMs?: number
}

export default function Toast({ toast, onDismiss, autoDismissMs = 4000 }: ToastProps) {
  useEffect(() => {
    if (!toast || toast.variant === 'error' || toast.variant === 'warning') {
      return
    }
    const timer = window.setTimeout(onDismiss, autoDismissMs)
    return () => {
      window.clearTimeout(timer)
    }
  }, [toast, onDismiss, autoDismissMs])

  if (!toast) {
    return null
  }

  const role = toast.variant === 'error' || toast.variant === 'warning' ? 'alert' : 'status'

  return (
    <div className={`toast toast-${toast.variant}`} role={role} aria-live="polite">
      <span className="toast-message">{toast.message}</span>
      <button
        type="button"
        className="toast-close"
        onClick={onDismiss}
        aria-label="Dismiss notification"
      >
        ×
      </button>
    </div>
  )
}
