// Memory only: do not persist private question text across sessions.
let revision = 0
let channel: BroadcastChannel | undefined
function listen() {
  if (!channel && typeof window !== 'undefined' && typeof BroadcastChannel !== 'undefined') {
    channel = new BroadcastChannel('interviewflow-library-cache')
    channel.onmessage = () => { revision++ }
  }
}
export const libraryCacheRevision = () => { listen(); return revision }
export function invalidateLibraryCache() {
  listen(); revision++
  // Invalidation only; never put private question text into cross-tab messages.
  channel?.postMessage('invalidate')
}
