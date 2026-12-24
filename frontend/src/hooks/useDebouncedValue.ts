import { useEffect, useRef, useState } from 'react'

export function useDebouncedValue<T>(
  value: T,
  delayMs = 300,
  onDebouncedChange?: (nextValue: T) => void,
): T {
  const [debouncedValue, setDebouncedValue] = useState(value)
  const onDebouncedChangeRef = useRef(onDebouncedChange)

  useEffect(() => {
    onDebouncedChangeRef.current = onDebouncedChange
  }, [onDebouncedChange])

  useEffect(() => {
    if (Object.is(value, debouncedValue)) {
      return
    }
    const timer = window.setTimeout(() => {
      setDebouncedValue(value)
      onDebouncedChangeRef.current?.(value)
    }, delayMs)

    return () => {
      window.clearTimeout(timer)
    }
  }, [value, debouncedValue, delayMs])

  return debouncedValue
}
