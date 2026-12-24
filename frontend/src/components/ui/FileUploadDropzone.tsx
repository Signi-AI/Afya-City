import { type ChangeEvent, type DragEvent, useEffect, useId, useRef, useState } from 'react'

import {
  ACCEPTED_UPLOAD_EXTENSIONS,
  formatByteSize,
  getFileExtension,
  resolveUploadContentType,
} from '../../api/uploads'

interface FileUploadDropzoneProps {
  selectedFile: File | null
  disabled?: boolean
  onFileSelect: (file: File) => void
  onFileClear: () => void
}

function isPreviewableImage(file: File): boolean {
  const extension = getFileExtension(file.name)
  return (
    file.type.startsWith('image/') ||
    extension === '.png' ||
    extension === '.jpg' ||
    extension === '.jpeg'
  )
}

function getDocumentKindLabel(file: File): string {
  const extension = getFileExtension(file.name)
  switch (extension) {
    case '.csv':
      return 'CSV'
    case '.xlsx':
    case '.xls':
      return 'XLS'
    case '.docx':
      return 'DOC'
    case '.pdf':
      return 'PDF'
    case '.png':
    case '.jpg':
    case '.jpeg':
      return 'IMG'
    default:
      return 'FILE'
  }
}

export default function FileUploadDropzone({
  selectedFile,
  disabled = false,
  onFileSelect,
  onFileClear,
}: FileUploadDropzoneProps) {
  const fileInputId = useId()
  const cameraInputId = useId()
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const cameraInputRef = useRef<HTMLInputElement | null>(null)
  const previewImgRef = useRef<HTMLImageElement | null>(null)
  const [isDragging, setIsDragging] = useState(false)

  const showImagePreview = Boolean(
    selectedFile &&
      isPreviewableImage(selectedFile) &&
      typeof URL.createObjectURL === 'function',
  )

  useEffect(() => {
    const imgElement = previewImgRef.current
    if (!imgElement || !selectedFile || !showImagePreview) {
      return
    }
    const objectUrl = URL.createObjectURL(selectedFile)
    imgElement.src = objectUrl
    return () => {
      imgElement.removeAttribute('src')
      URL.revokeObjectURL(objectUrl)
    }
  }, [selectedFile, showImagePreview])

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (file) {
      onFileSelect(file)
    }
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    if (!disabled) {
      setIsDragging(true)
    }
  }

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setIsDragging(false)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setIsDragging(false)
    if (disabled) {
      return
    }
    const file = event.dataTransfer.files?.[0]
    if (file) {
      onFileSelect(file)
    }
  }

  return (
    <div className="upload-dropzone-group">
      <input
        ref={fileInputRef}
        id={fileInputId}
        type="file"
        accept={ACCEPTED_UPLOAD_EXTENSIONS}
        className="sr-only-input"
        aria-label="Choose lab report file"
        disabled={disabled}
        onChange={handleInputChange}
      />
      <input
        ref={cameraInputRef}
        id={cameraInputId}
        type="file"
        accept="image/*"
        capture="environment"
        className="sr-only-input"
        aria-label="Take photo of lab slip"
        disabled={disabled}
        onChange={handleInputChange}
      />

      {!selectedFile ? (
        <div
          className={`dropzone-area${isDragging ? ' dropzone-area-dragging' : ''}${disabled ? ' dropzone-area-disabled' : ''}`}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          <div className="dropzone-icon" aria-hidden="true">
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 16V4m0 0-4 4m4-4 4 4" />
              <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
            </svg>
          </div>
          <p className="dropzone-title">Select a weekly lab report or photograph a lab slip</p>
          <p className="dropzone-hint">
            Supported: CSV, Excel (.xlsx, .xls), Word (.docx), PDF, PNG, or JPEG (up to 25 MB)
          </p>
          <div className="dropzone-actions">
            <button
              type="button"
              className="btn-primary"
              disabled={disabled}
              onClick={() => fileInputRef.current?.click()}
            >
              Choose report file
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={disabled}
              onClick={() => cameraInputRef.current?.click()}
            >
              Take photo (camera)
            </button>
          </div>
        </div>
      ) : (
        <div className="selected-file-card">
          <div className="selected-file-body">
            {showImagePreview ? (
              <img
                ref={previewImgRef}
                alt={`Preview of ${selectedFile.name}`}
                className="selected-file-thumb"
              />
            ) : (
              <div className="selected-file-doc-badge" aria-hidden="true">
                {getDocumentKindLabel(selectedFile)}
              </div>
            )}
            <div className="selected-file-meta">
              <strong className="selected-file-name">{selectedFile.name}</strong>
              <span className="selected-file-sub">
                {formatByteSize(selectedFile.size)} • {resolveUploadContentType(selectedFile)}
              </span>
            </div>
          </div>

          <div className="selected-file-actions">
            <button
              type="button"
              className="btn-secondary"
              disabled={disabled}
              onClick={() => fileInputRef.current?.click()}
            >
              Change file
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={disabled}
              onClick={() => cameraInputRef.current?.click()}
            >
              Retake photo
            </button>
            <button
              type="button"
              className="btn-danger-outline"
              disabled={disabled}
              onClick={onFileClear}
            >
              Remove
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
