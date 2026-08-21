import { KnowledgeView } from './KnowledgeView'

export const metadata = { title: 'Knowledge Base' }

export default function KnowledgePage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Knowledge Base</h1>
        <p className="text-muted-foreground mt-1">
          Upload documents to teach your AI receptionist about your business.
        </p>
      </div>
      <KnowledgeView />
    </div>
  )
}
