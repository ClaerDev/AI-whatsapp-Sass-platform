import { ConversationDetailView } from './ConversationDetailView'

interface Props {
  params: { id: string }
}

export function generateMetadata({ params }: Props) {
  return { title: `Conversation ${params.id}` }
}

export default function ConversationDetailPage({ params }: Props) {
  return (
    <div className="flex flex-col h-full">
      <ConversationDetailView conversationId={params.id} />
    </div>
  )
}
