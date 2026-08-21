import { LeadListView } from './LeadListView'

export const metadata = {
  title: 'Leads',
}

export default function LeadsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Leads</h1>
        <p className="text-muted-foreground mt-1">
          View and manage qualified leads from your conversations.
        </p>
      </div>
      <LeadListView />
    </div>
  )
}
