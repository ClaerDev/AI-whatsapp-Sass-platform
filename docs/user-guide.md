# AI Receptionist Platform — Business Owner User Guide

Welcome to the AI Receptionist Platform. This guide covers everything you need to configure your AI receptionist, manage customer conversations, and get the most out of your dashboard.

---

## Table of Contents

1. [What Is the AI Receptionist Platform?](#1-what-is-the-ai-receptionist-platform)
2. [Getting Started](#2-getting-started)
3. [Dashboard Overview](#3-dashboard-overview)
4. [Conversations](#4-conversations)
5. [Leads](#5-leads)
6. [Appointments](#6-appointments)
7. [Knowledge Base Management](#7-knowledge-base-management)
8. [Connecting WhatsApp Business](#8-connecting-whatsapp-business)
9. [Connecting Google Calendar](#9-connecting-google-calendar)
10. [Business Settings](#10-business-settings)
11. [FAQ and Tips](#11-faq-and-tips)

---

## 1. What Is the AI Receptionist Platform?

The AI Receptionist Platform gives your business a 24/7 AI assistant that communicates with customers over WhatsApp. Once you connect your WhatsApp Business account and upload information about your business, the AI takes care of the routine work:

- **Answers questions** about your services, pricing, and hours using your own knowledge base
- **Qualifies leads** by collecting customer contact details and understanding their needs
- **Books appointments** by checking your Google Calendar availability and confirming with customers
- **Sends reminders and follow-ups** automatically
- **Hands off to a human** when the conversation needs a personal touch

Your dashboard gives you full visibility into every conversation, lead, and appointment — and lets you step in and respond directly whenever you need to.

---

## 2. Getting Started

### 2.1 Registration

1. Go to the platform URL and click **Get Started**.
2. Fill in your business name and your email address, then create a password.
3. Click **Create Account**. You will be logged in immediately and taken to your dashboard.

Your account is completely isolated from other businesses on the platform. Your customers, conversations, and knowledge base are visible only to you.

### 2.2 Initial Setup Checklist

Complete these steps in order to get your AI receptionist running:

| Step | Where | Status |
|------|--------|--------|
| Upload knowledge base documents | Settings → Knowledge Base | Required |
| Configure your greeting message | Settings → Business Settings | Recommended |
| Set your business hours | Settings → Business Settings | Recommended |
| Connect WhatsApp Business | Settings → Integrations | Required to receive messages |
| Connect Google Calendar | Settings → Integrations | Required for appointment booking |
| Review AI configuration | Settings → AI Configuration | Optional |

You can complete these steps at any time. The AI receptionist becomes active as soon as WhatsApp is connected and at least one knowledge document has finished processing.

---

## 3. Dashboard Overview

After logging in you land on the main dashboard at `/dashboard`. This page gives you a high-level view of your business activity.

### 3.1 Summary Metrics

The top of the page shows key counters for the current period:

- **Active Conversations** — conversations where the AI or a human is actively engaged
- **New Leads** — leads created since your last visit
- **Appointments Today** — appointments scheduled for today
- **Pending Handovers** — conversations waiting for a human response

### 3.2 Navigation

The left sidebar provides access to every section:

| Link | Description |
|------|-------------|
| Dashboard | Home overview and metrics |
| Conversations | All customer conversations |
| Leads | Captured and qualified lead records |
| Appointments | Scheduled bookings and calendar view |
| Knowledge Base | Documents and search testing |
| Settings | Business profile, AI config, integrations |

---

## 4. Conversations

Go to **Conversations** in the sidebar or navigate to `/dashboard/conversations`.

### 4.1 Conversations List

The list shows every conversation your business has had, sorted by most recent activity. Each row displays:

- Customer phone number and name (if collected)
- Conversation status badge
- Last message preview
- Timestamp of last activity

**Status badges:**

| Status | Meaning |
|--------|---------|
| Active | AI is handling the conversation |
| Waiting for Human | Escalated — a human response is needed |
| Resolved | Conversation has been closed |
| Archived | Inactive conversation moved to archive |

**Filtering and search:**

Use the filter bar at the top to narrow by status. The search box matches customer name or phone number.

**Pagination:** Conversations are shown in pages of 25. Use the navigation controls at the bottom to move between pages.

### 4.2 Conversation Detail

Click any conversation to open the detail view at `/dashboard/conversations/[id]`.

You will see:

- The full message history in chronological order, with clear labels for messages sent by the AI, the customer, or a human agent
- Conversation metadata: start time, customer phone, current status
- A message input box at the bottom for sending a human response

The page refreshes automatically so you see new messages as they arrive.

### 4.3 Responding as a Human

When a conversation is in **Waiting for Human** status:

1. Type your message in the input box at the bottom of the conversation.
2. Click **Send**. Your message is delivered to the customer via WhatsApp immediately.
3. The conversation remains in **Waiting for Human** until you explicitly resolve it or return it to AI handling.

You can also send a message in any active conversation to interject — for example, to add context or correct the AI.

### 4.4 Changing Conversation Status

Use the status controls at the top right of the detail view:

- **Escalate to Human** — moves the conversation to **Waiting for Human** and notifies the customer that a person will respond shortly
- **Resolve** — closes the conversation and marks it resolved
- **Return to AI** — hands the conversation back to the AI receptionist (only shown when status is Waiting for Human)

### 4.5 How Handovers Are Triggered Automatically

The AI escalates to a human automatically when:

- The customer explicitly asks ("I want to speak to a person" or similar)
- The AI cannot find relevant information after several attempts
- The AI detects a complaint, refund request, or similarly complex topic
- The customer appears distressed

You receive an in-dashboard notification and a status badge change when this happens.

---

## 5. Leads

Go to **Leads** in the sidebar or navigate to `/dashboard/leads`.

### 5.1 What Is a Lead?

A lead is a customer record created when the AI collects enough information during a conversation — typically the customer's name, phone number, and service interest. Leads represent potential customers who have expressed interest in your business.

### 5.2 Leads List

The list shows all leads with:

- Customer name and phone number
- Email address (if collected)
- Service interest
- Qualification status badge
- Date created

**Status badges:**

| Status | Meaning |
|--------|---------|
| New | Freshly captured, not yet reviewed |
| Contacted | You have reached out to this lead |
| Qualified | Lead meets your criteria |
| Disqualified | Lead is not a good fit |
| Converted | Lead became a paying customer |

**Filtering:** Use the status filter and date range picker to narrow the list. The search box matches name, phone, or email.

### 5.3 Lead Detail and Editing

Click a lead to open the detail view. You can:

- Edit the customer's name, email, and service interest
- Change the qualification status using the dropdown
- Add notes in the free-text notes field
- Jump to the related conversation or appointment using the linked buttons

Click **Save** to confirm any changes.

### 5.4 Tips for Managing Leads

- Review **New** leads daily so they don't go stale.
- Use the **Notes** field to record call outcomes or follow-up reminders.
- Mark leads **Converted** once they book or purchase so your conversion metrics stay accurate.

---

## 6. Appointments

Go to **Appointments** in the sidebar or navigate to `/dashboard/appointments`.

### 6.1 Appointments List

The list view shows upcoming and past appointments with:

- Customer name and phone
- Service type
- Start time and date
- Appointment status

**Status badges:**

| Status | Meaning |
|--------|---------|
| Pending | Booked but not yet confirmed |
| Confirmed | Appointment is confirmed |
| Completed | Appointment has taken place |
| Canceled | Appointment was canceled |
| Rescheduled | Appointment has been moved |

Use the status filter and date range picker to focus on a specific window. Toggle between **day**, **week**, and **month** views using the buttons above the calendar.

### 6.2 Appointment Detail and Management

Click an appointment to open the detail modal. From here you can:

- **Confirm** a pending appointment
- **Cancel** the appointment (the customer is notified via WhatsApp)
- **Reschedule** by selecting a new date and time
- View the linked lead and conversation

Changes you make here are automatically synced to your connected Google Calendar.

### 6.3 How Appointments Are Created

When the AI is handling a booking request:

1. It asks the customer for their preferred date and time.
2. It checks your Google Calendar for availability.
3. It proposes available slots and confirms the customer's choice.
4. The appointment is created in your dashboard and a calendar event is added to Google Calendar.
5. The customer receives a confirmation message on WhatsApp.

This only works if Google Calendar is connected. See [Section 9](#9-connecting-google-calendar).

---

## 7. Knowledge Base Management

Go to **Knowledge Base** in the sidebar or navigate to `/dashboard/knowledge`.

### 7.1 How the AI Uses Your Documents

When a customer asks a question, the AI searches your knowledge base for the most relevant information before composing a reply. The better your documents, the more accurate and helpful the answers.

The process works like this:

1. You upload a document (e.g., your service list or FAQ).
2. The platform splits the document into sections and generates a mathematical representation (embedding) for each one.
3. When a customer asks something, the AI finds the sections most similar to their question and uses them to write a response.

The AI only ever uses knowledge from your own documents. It never mixes in information from other businesses.

### 7.2 Uploading Documents

On the Knowledge Base page you will see an upload area:

1. Drag and drop a file onto the upload area, or click **Browse** to select one.
2. Supported file types: **PDF**, **plain text (.txt)**, **Markdown (.md)**.
3. Give the document a descriptive title if prompted.
4. Click **Upload**.

The document appears in the list immediately with a **Processing** status. Processing usually completes within a minute or two depending on document length. Once complete, the status changes to **Ready** and the AI can use it.

**File size limit:** 10 MB per document.

### 7.3 Deleting Documents

Find the document in the list, click the three-dot menu on the right, and select **Delete**. A confirmation prompt appears before the document is permanently removed. Deletion also removes the associated embeddings, so the AI will no longer use that content.

### 7.4 Testing Your Knowledge Base

Use the search panel on the right side of the Knowledge Base page to test retrieval:

1. Type a question a customer might ask (e.g., "What are your opening hours?").
2. Click **Search**.
3. The panel shows the most relevant document sections along with a similarity score (0–1, where 1 is a perfect match).

This helps you verify that the AI will find the right information. If a relevant section scores below 0.5, the answer quality may be low — consider rewriting or adding more detail to that part of your documentation.

### 7.5 Best Practices for Knowledge Base Content

**Write in clear, direct language.** The AI extracts meaning from your text, so plain sentences work better than bullet-heavy formatting for factual content.

**Cover your most common questions.** Think about the questions your front desk or inbox receives most often and make sure the answers are clearly stated somewhere in your documents.

**Be specific with prices and services.** Vague descriptions like "competitive pricing" are harder for the AI to use than "Initial consultation: $80 for 45 minutes."

**Keep documents focused.** One document per topic (services, pricing, cancellation policy, FAQ) is easier to maintain and retrieves more accurately than a single large document covering everything.

**Update documents when things change.** Delete the old version and upload a new one. The AI will use the latest content immediately after processing completes.

**Avoid images and tables in PDFs.** The platform extracts text from PDFs. Embedded images and complex tables may not be read correctly. Convert tables to plain lists if needed.

---

## 8. Connecting WhatsApp Business

WhatsApp integration is required for your AI receptionist to communicate with customers. You need a WhatsApp Business Account and a Meta Developer App.

### 8.1 Prerequisites

Before you begin, have the following ready:

- A **WhatsApp Business Account** (created through Meta Business Suite at business.facebook.com)
- A **Meta Developer App** with the WhatsApp Business product added (at developers.facebook.com)
- A **dedicated phone number** verified in your Meta App for WhatsApp — this is the number customers will message
- Your Meta App's **Phone Number ID** and **WhatsApp Business Account ID** (found in the Meta App dashboard under WhatsApp → API Setup)
- A **Permanent System User Access Token** with the `whatsapp_business_messaging` permission

### 8.2 Step-by-Step Connection Guide

1. In the dashboard, go to **Settings → Integrations**.
2. In the WhatsApp section, click **Connect WhatsApp**.
3. Enter the following values from your Meta App:
   - Phone Number ID
   - WhatsApp Business Account ID
   - Access Token
4. Click **Save**. The platform stores your credentials securely.

### 8.3 Configuring the Webhook in Meta

Meta needs to know where to send incoming messages. You must configure a webhook in your Meta App:

1. In your Meta App dashboard, go to **WhatsApp → Configuration**.
2. Click **Edit** next to the Webhook section.
3. Set the **Callback URL** to:
   ```
   https://your-platform-domain.com/api/v1/webhooks/whatsapp
   ```
4. Set the **Verify Token** to the value shown in your dashboard under Settings → Integrations → WhatsApp → Webhook Verify Token.
5. Click **Verify and Save**.
6. Under **Webhook Fields**, subscribe to **messages**.

Once verified, Meta will forward all incoming WhatsApp messages to your platform in real time.

### 8.4 Testing the Connection

Send a message to your connected WhatsApp number from any phone. Within a few seconds you should see a new conversation appear in your dashboard under **Conversations**. The AI will reply automatically if you have at least one knowledge document with **Ready** status.

### 8.5 Troubleshooting

| Problem | What to check |
|---------|--------------|
| No conversations appear after sending a message | Confirm the webhook is verified in Meta and subscribed to "messages" |
| AI replies with "I don't have information on that" | Upload knowledge base documents and wait for processing to complete |
| "Invalid access token" error | Regenerate your System User Access Token in Meta Business Suite and update it in Settings |
| Webhook verification fails | Double-check the Verify Token matches exactly — it is case-sensitive |

---

## 9. Connecting Google Calendar

Google Calendar integration enables the AI to check your availability and book appointments on your behalf.

### 9.1 Prerequisites

- A Google account with access to the calendar you want to use for appointments
- You must be logged in to that Google account in your browser when you complete the connection

### 9.2 OAuth Flow Walkthrough

1. In the dashboard, go to **Settings → Integrations**.
2. In the Google Calendar section, click **Connect Google Calendar**.
3. You are redirected to Google's sign-in page. Sign in with the Google account that owns the calendar.
4. Google shows a permissions screen. Click **Allow** to grant the platform access to read and write calendar events.
5. You are redirected back to the dashboard. The Google Calendar section now shows a **Connected** badge.

The platform stores an access token that refreshes automatically, so you will not need to reconnect unless you revoke access from your Google account settings.

### 9.3 Managing Calendar Availability

Your calendar availability is determined by your Google Calendar events. The AI treats any existing event as a busy slot and will not book over it.

**To control availability:**

- Block off time in Google Calendar for lunch, personal time, or unavailable periods — the AI will not offer those slots.
- Your **business hours** (configured in Settings) further limit the slots the AI can offer. Slots outside business hours are never proposed, even if the calendar is empty.

### 9.4 Revoking Calendar Access

To disconnect Google Calendar:

1. Go to **Settings → Integrations**.
2. Click **Disconnect** next to Google Calendar.
3. Optionally, also revoke access in your Google account at myaccount.google.com → Security → Third-party access.

After disconnecting, the AI will inform customers that online booking is unavailable and ask them to contact you directly.

---

## 10. Business Settings

Go to **Settings** in the sidebar or navigate to `/dashboard/settings`.

### 10.1 Business Profile

The basic information used throughout the platform:

- **Business Name** — displayed in outgoing messages where appropriate
- **Phone Number** — your WhatsApp Business phone number (set when you connect WhatsApp)
- **Greeting Message** — the first message the AI sends when a customer starts a new conversation. Make it friendly and tell customers what your AI can help with.

Example greeting:
> Hi! Thanks for reaching out to Sunrise Clinic. I'm an AI assistant and I can help you with appointment bookings, service information, and pricing. How can I help you today?

### 10.2 Business Hours

Business hours tell the AI when it can offer appointment slots and set customer expectations for response times.

1. Toggle each day on or off.
2. For active days, set the opening and closing time.
3. Click **Save Business Hours**.

Outside these hours, the AI can still answer questions but will not offer appointment slots. You can customize what the AI says when customers contact you outside hours in the greeting message.

### 10.3 AI Configuration

Fine-tune how the AI communicates with your customers:

| Setting | Description | Default |
|---------|-------------|---------|
| **Tone / Formality** | How formal the AI sounds. Options: Formal, Neutral, Friendly | Neutral |
| **Response Length** | How long AI responses are. Options: Concise, Balanced, Detailed | Balanced |
| **Temperature** | Controls creativity vs. consistency. Lower = more predictable, higher = more varied (0.0–1.0) | 0.3 |

**Recommendations:**
- Medical and legal practices benefit from **Formal** tone.
- Salons, gyms, and retail businesses often suit **Friendly** tone.
- Keep **Temperature** below 0.5 for factual, consistent answers. Raise it slightly if replies feel repetitive.

Click **Save AI Configuration** after making changes. New settings apply to the next incoming message.

### 10.4 Integrations Status

The bottom of the Settings page shows the connection status of each integration:

- **WhatsApp** — shows your connected phone number or a Connect button
- **Google Calendar** — shows Connected/Disconnected and the connected email address

Use these cards to connect, update, or disconnect each integration.

---

## 11. FAQ and Tips

### Why is the AI giving incorrect or irrelevant answers?

The AI can only answer based on what is in your knowledge base. If answers are wrong or off-topic:

1. Open **Knowledge Base** and run a test search for the customer's question.
2. Check whether the returned chunks contain the right information.
3. If not, add or update a document with the correct information.

### How do I prevent the AI from booking outside my working hours?

Set your business hours under **Settings → Business Hours**. The AI will only offer slots within those hours.

### A customer messaged but no conversation appeared in the dashboard.

Check that:
1. Your WhatsApp webhook is verified and subscribed to **messages** in the Meta App dashboard.
2. The phone number the customer messaged matches the number connected in your Settings.

### Can I have multiple human agents responding to conversations?

Each account currently supports one set of login credentials per business. Multiple team members can share the login to monitor and respond to conversations.

### How do I archive old conversations?

Conversations are archived automatically after a period of inactivity. You can manually resolve a conversation using the **Resolve** button in the conversation detail view, which moves it out of the active list.

### What happens if the AI cannot answer a question?

If the AI cannot find relevant information in your knowledge base after a few attempts, it will automatically escalate the conversation to a human and tell the customer that someone will follow up. You will see the conversation appear under **Waiting for Human** in your dashboard.

### Will the AI ever make up information?

The AI is designed to use only your knowledge base. When it cannot find a relevant answer, it escalates to a human rather than guessing. Using a low temperature setting (0.3 or below) in AI Configuration also reduces the chance of unexpected responses.

### How do I test the full flow before going live?

1. Upload at least one knowledge document and wait for it to reach **Ready** status.
2. Connect WhatsApp and configure the webhook.
3. Send a test message to your WhatsApp number from a personal phone.
4. Watch the conversation appear in the dashboard and verify the AI responds correctly.
5. Use the Knowledge Base search panel to check the quality of retrieved content.

---

*For technical support, contact your platform administrator or refer to the deployment guide in `docs/deployment-guide.md`.*
