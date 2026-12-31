import { type FormEvent, type ReactNode, useEffect, useId } from 'react'

interface ModalProps {
  open: boolean
  title: string
  description?: string
  onClose: () => void
  onSubmit?: (event: FormEvent<HTMLFormElement>) => void
  submitLabel?: string
  submitVariant?: 'primary' | 'danger'
  submitting?: boolean
  children: ReactNode
}

export default function Modal({
  open,
  title,
  description,
  onClose,
  onSubmit,
  submitLabel = 'Save',
  submitVariant = 'primary',
  submitting = false,
  children,
}: ModalProps) {
  const titleId = useId()
  const descriptionId = useId()

  useEffect(() => {
    if (!open) {
      return
    }
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !submitting) {
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)

    return () => {
      document.body.style.overflow = previousOverflow
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [open, submitting, onClose])

  if (!open) {
    return null
  }

  const handleBackdropClick = () => {
    if (!submitting) {
      onClose()
    }
  }

  const submitButtonClass = submitVariant === 'danger' ? 'btn-danger-solid' : 'btn-primary'

  return (
    <div className="modal-backdrop" onClick={handleBackdropClick}>
      <div
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="modal-header">
          <div className="modal-title-group">
            <h2 id={titleId}>{title}</h2>
            {description && (
              <p id={descriptionId} className="modal-description">
                {description}
              </p>
            )}
          </div>
          <button
            type="button"
            className="modal-close-btn"
            aria-label="Close dialog"
            disabled={submitting}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        {onSubmit ? (
          <form className="modal-form" onSubmit={onSubmit} noValidate>
            <div className="modal-body">{children}</div>
            <div className="modal-footer">
              <button
                type="button"
                className="btn-secondary modal-footer-btn"
                disabled={submitting}
                onClick={onClose}
              >
                Cancel
              </button>
              <button
                type="submit"
                className={`${submitButtonClass} modal-footer-btn`}
                disabled={submitting}
              >
                {submitting ? 'Saving…' : submitLabel}
              </button>
            </div>
          </form>
        ) : (
          <>
            <div className="modal-body">{children}</div>
            <div className="modal-footer">
              <button
                type="button"
                className="btn-secondary modal-footer-btn"
                disabled={submitting}
                onClick={onClose}
              >
                Close
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
