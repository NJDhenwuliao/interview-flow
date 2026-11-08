import { useAuthStore } from '@/stores/auth'
import { libraryCacheRevision } from './libraryCache'

// Short-lived, user-scoped snapshots; a write or session change invalidates them.
const entries = new Map<string, { revision:number; at:number; value:unknown }>()
let previousOwner = ''
export async function memoryQuery<T>(key:string, query:()=>Promise<T>, force=false):Promise<T> {
  const owner = useAuthStore().user?.id || ''
  if(owner!==previousOwner){entries.clear();previousOwner=owner}
  const revision = libraryCacheRevision(), cached=entries.get(key)
  if(owner && !force && cached?.revision===revision && Date.now()-cached.at<30000) return structuredClone(cached.value) as T
  const value=await query()
  if(owner && owner===previousOwner && revision===libraryCacheRevision())entries.set(key,{revision,at:Date.now(),value:structuredClone(value)})
  return value
}
