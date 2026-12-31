---
title: Turn an email into a task in Daycue
type: how-to
domain: super-productivity
---

# Turn an email into a task in Daycue

> **How-to guide**: Add a task to Today after you review an email.
> Use Daycue 0.6 for Mac with a Gmail account.

Open **AI assistant** in the sidebar and select **Settings**.
Select **Enable assistant**.

## Connect Gmail directly

1. Enable the Gmail API in your Google Cloud project.
2. Create a desktop OAuth client and download its JSON file.
   If you use two accounts, choose an external audience and add both as test users.
3. Select **Import client JSON** and pick the file.
4. Select **Sign in with Google** and grant read access in your browser.
5. Return to Daycue and wait for the account to appear.
   Repeat the sign-in step for each mailbox.
6. For local summaries, select **Start sync** beside each account.
   To use ChatGPT for the first batch, set it up before you start the sync.

## Use ChatGPT for new mail

1. Select **Continue with ChatGPT** and allow plan use in your browser.
2. Return to **Settings**, select **Model & inboxes**, and pick a model.
   Choose a reasoning effort if the model offers one.
3. Check each mailbox you want the model to read.
   Review the data you agree to send and select **Save provider**.
4. Under **Privacy & account**, enter the addresses or domains you want to keep local.
   Select **Start sync** or save the mailbox settings if you already started it.

Only use a provider that can handle the mail under your data policy.
New messages can use your plan allowance.
To stop sending mail to the model, open **Manage connection** and select **Switch to local rules**.

## Add work context to selected inboxes

Skip this step to keep personal context off.

1. In **Settings**, open **Personal context** and select **Import or write context**.
2. Select **Copy prompt**, send it in ChatGPT, and paste the reply into the draft.
   For a Claude memory ZIP, select **Choose file**, check the notes you want, and select **Add to draft**.
3. Edit the draft to remove private details. Use at most 4,000 characters.
4. Choose **Save locally** to keep the draft on this Mac without sending it to a model.
   To share it when you analyze mail, select **Use this context for email analysis** and check the inboxes.
5. Select **Save and enable** and confirm.
   Each eligible request includes the full draft and uses extra input tokens.

Select **Turn off** to keep the text on your Mac without sending it in future requests.
Use **Delete context** to remove the local copy.

## Analyze mail you received earlier

1. Open **Sync & usage** and check the count for each mailbox.
2. Select **Analyze remaining** to skip emails that already have an AI summary.
3. Check the number of emails and confirm.
   Each request can use your plan allowance.
4. If you reach a limit, check your allowance before you select **Resume queue**.
   Select **Retry failed** to submit failed items again.

## Review a suggestion

1. Open **To review**. Check the subject, sender and reason.
2. Select **Add task** and edit the title.
3. Select **Confirm and add**. Check that the task appears in **Today** and **Inbox**.

To skip a suggestion, select **Dismiss**.
To bring it back, find it in **All mail** and select **Send to review**.

## Related

- [Time block your day](time-block-your-day.md)
- [Turn off features you do not need](turn-off-features-you-do-not-need.md)
