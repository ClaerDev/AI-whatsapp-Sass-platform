import { ConversationListView } from './ConversationListView'

export const metadata = {
  title: 'Conversations',
}

export default function ConversationsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Conversations</h1>
        <p className="text-muted-foreground mt-1">
          Monitor and manage customer conversations in real time.
        </p>
      </div>
      <ConversationListView />
    </div>
  )
}
