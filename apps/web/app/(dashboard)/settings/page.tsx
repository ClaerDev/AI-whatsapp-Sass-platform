import { SettingsView } from './SettingsView'

export const metadata = { title: 'Settings' }

export default function SettingsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-muted-foreground mt-1">
          Configure your business profile, hours, AI behavior, and integrations.
        </p>
      </div>
      <SettingsView />
    </div>
  )
}
