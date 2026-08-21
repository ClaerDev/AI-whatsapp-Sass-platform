import { AppointmentListView } from './AppointmentListView'

export const metadata = {
  title: 'Appointments',
}

export default function AppointmentsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Appointments</h1>
        <p className="text-muted-foreground mt-1">
          Manage bookings and calendar appointments.
        </p>
      </div>
      <AppointmentListView />
    </div>
  )
}
