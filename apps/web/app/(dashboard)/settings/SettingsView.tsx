'use client'

import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { BusinessProfileForm } from '@/components/settings/BusinessProfileForm'
import { BusinessHoursForm } from '@/components/settings/BusinessHoursForm'
import { AIConfigForm } from '@/components/settings/AIConfigForm'
import { IntegrationsPanel } from '@/components/settings/IntegrationsPanel'

export function SettingsView() {
  return (
    <Tabs defaultValue="profile" className="space-y-4">
      <TabsList aria-label="Settings categories">
        <TabsTrigger value="profile">Profile</TabsTrigger>
        <TabsTrigger value="hours">Business Hours</TabsTrigger>
        <TabsTrigger value="ai">AI Configuration</TabsTrigger>
        <TabsTrigger value="integrations">Integrations</TabsTrigger>
      </TabsList>

      {/* Profile tab */}
      <TabsContent value="profile">
        <Card>
          <CardHeader>
            <CardTitle>Business Profile</CardTitle>
            <CardDescription>
              Update your business name and the greeting message your AI receptionist uses when
              welcoming new customers.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <BusinessProfileForm />
          </CardContent>
        </Card>
      </TabsContent>

      {/* Business Hours tab */}
      <TabsContent value="hours">
        <Card>
          <CardHeader>
            <CardTitle>Business Hours</CardTitle>
            <CardDescription>
              Set your operating hours for each day of the week. The AI will let customers know when
              you&apos;re open and adjust its responses accordingly.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <BusinessHoursForm />
          </CardContent>
        </Card>
      </TabsContent>

      {/* AI Configuration tab */}
      <TabsContent value="ai">
        <Card>
          <CardHeader>
            <CardTitle>AI Configuration</CardTitle>
            <CardDescription>
              Fine-tune how your AI receptionist communicates. Changes apply to all future
              conversations.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <AIConfigForm />
          </CardContent>
        </Card>
      </TabsContent>

      {/* Integrations tab */}
      <TabsContent value="integrations">
        <Card>
          <CardHeader>
            <CardTitle>Integrations</CardTitle>
            <CardDescription>
              Connect external services to power your AI receptionist&apos;s messaging and calendar
              capabilities.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <IntegrationsPanel />
          </CardContent>
        </Card>
      </TabsContent>
    </Tabs>
  )
}
