"""Official user-delegated Google and Microsoft APIs with operation-selected scopes."""

import base64
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr
from urllib.parse import quote

from .base import Adapter, AdapterError, component, read, write

GOOGLE = "https://www.googleapis.com/auth/"
DRIVE = GOOGLE + "drive.file"
GMAIL = GOOGLE + "gmail.readonly"
CAL = GOOGLE + "calendar.events"


def recipient(address):
    if "\n" in address or "\r" in address or parseaddr(address)[1] != address or "@" not in address:
        raise AdapterError("Specify one recipient email address without display name")
    return address


def interval(p):
    try:
        start, end = datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"])
    except ValueError:
        raise AdapterError("Use ISO-8601 timestamps with time zones") from None
    if not start.tzinfo or not end.tzinfo or start >= end:
        raise AdapterError("Supply ordered ISO-8601 dates with time zones")
    return {"start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}


class Google(Adapter):
    name = "Google Workspace / personal Google"
    config_fields = ("domain",)
    authorize_url = "https://accounts.google.com/o/oauth2/v2/auth"
    token_url = "https://oauth2.googleapis.com/token"
    base_scopes = ("openid", "email")
    note = "Verify hosted domain and account. Files are limited to those granted to the app."
    operations = {
        "gmail.list": read("Search messages", "", "query page", GMAIL),
        "gmail.get": read("Read a message", "id", "", GMAIL),
        "gmail.send": write("Send plain-text mail", "to subject text", "", GOOGLE + "gmail.send"),
        "drive.list": read("List app-accessible files", "", "query page", DRIVE),
        "drive.get": read("Read file metadata", "id", "", DRIVE),
        "drive.create": write("Create a file or folder", "name", "parent mime", DRIVE),
        "calendar.list": read("List events", "", "calendar after page", CAL + ".readonly"),
        "calendar.get": read("Read an event", "id", "calendar", CAL + ".readonly"),
        "calendar.create": write("Schedule an event", "title start end", "description calendar", CAL),
        "calendar.update": write("Reschedule an event", "id start end", "calendar", CAL),
        "docs.create": write("Create a document", "title", "", DRIVE),
        "docs.get": read("Read a document", "id", "", DRIVE),
        "docs.append": write("Append to a document", "id text", "", DRIVE),
        "sheets.create": write("Create a spreadsheet", "title", "", DRIVE),
        "sheets.read": read("Read cells", "id range", "", DRIVE),
        "sheets.append": write("Append rows as literal values", "id range values", "", DRIVE),
        "sheets.update": write("Update cells as literal values", "id range values", "", DRIVE),
    }

    def validate(self):
        super().validate()
        if self.record["boundary"] == "organization" and not self.config.get("domain"):
            raise AdapterError("Set the verified Google Workspace domain")
        if self.record["boundary"] == "personal" and self.config.get("domain"):
            raise AdapterError("Personal connections cannot specify a hosted domain")

    def authorization(self):
        return {
            "access_type": "offline",
            "prompt": "consent select_account",
            **({"hd": self.config["domain"]} if "domain" in self.config else {}),
        }

    async def probe(self):
        user = await self.api("GET", "https://openidconnect.googleapis.com/v1/userinfo")
        if user.get("email_verified") is not True or not user.get("email"):
            raise AdapterError("Expected a verified Google identity", auth=True)
        if self.record["boundary"] == "organization":
            if (user.get("hd") or "").lower() != self.config["domain"].lower():
                raise AdapterError("Wrong Workspace domain", auth=True)
        elif user.get("hd"):
            raise AdapterError("Select a personal account. Hosted domains are isolated.", auth=True)
        return user["email"]

    async def perform(self, op, p):
        self.check_operation(op, p)
        ident = component(p["id"]) if "id" in p else None
        page = {"pageToken": p["page"]} if p.get("page") else {}
        query = {"q": p["query"]} if p.get("query") else {}
        if op.startswith("gmail."):
            path = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
            if op == "gmail.list":
                return await self.api("GET", path, params={"maxResults": 25, **query, **page})
            if op == "gmail.get":
                return await self.api("GET", path + "/" + ident, params={"format": "full"})
            mail = EmailMessage()
            mail["To"] = recipient(p["to"])
            mail["From"] = self.record["identity"]
            mail["Subject"] = p["subject"]
            mail.set_content(p["text"])
            raw = base64.urlsafe_b64encode(mail.as_bytes()).decode()
            return await self.api("POST", path + "/send", json={"raw": raw})
        if op.startswith("drive."):
            path = "https://www.googleapis.com/drive/v3/files"
            fields = "id,name,mimeType,webViewLink,modifiedTime,parents"
            if op == "drive.list":
                return await self.api(
                    "GET",
                    path,
                    params={"pageSize": 25, "fields": f"nextPageToken,files({fields})", **page, **query},
                )
            if op == "drive.get":
                return await self.api("GET", path + "/" + ident, params={"fields": fields})
            data = {"name": p["name"], "mimeType": p.get("mime", "text/plain")}
            if "parent" in p:
                data["parents"] = [p["parent"]]
            return await self.api("POST", path, params={"fields": fields}, json=data)
        if op.startswith("calendar."):
            calendar = component(p.get("calendar", "primary"))
            path = f"https://www.googleapis.com/calendar/v3/calendars/{calendar}/events"
            if op == "calendar.list":
                after = {"timeMin": p["after"]} if p.get("after") else {}
                return await self.api(
                    "GET",
                    path,
                    params={
                        "maxResults": 25,
                        "singleEvents": True,
                        "orderBy": "startTime",
                        **page,
                        **after,
                    },
                )
            if op == "calendar.get":
                return await self.api("GET", path + "/" + ident)
            if op == "calendar.update":
                return await self.api("PATCH", path + "/" + ident, json=interval(p))
            return await self.api(
                "POST",
                path,
                json={"summary": p["title"], "description": p.get("description", ""), **interval(p)},
            )
        if op.startswith("docs."):
            path = "https://docs.googleapis.com/v1/documents"
            if op == "docs.get":
                return await self.api("GET", path + "/" + ident)
            if op == "docs.create":
                return await self.api("POST", path, json={"title": p["title"]})
            return await self.api(
                "POST",
                path + "/" + ident + ":batchUpdate",
                json={"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": p["text"]}}]},
            )
        path = "https://sheets.googleapis.com/v4/spreadsheets"
        if op == "sheets.create":
            return await self.api("POST", path, json={"properties": {"title": p["title"]}})
        cell_range = quote(p["range"], safe="")
        if cell_range in (".", ".."):
            raise AdapterError("Invalid sheet range")
        path += f"/{ident}/values/{cell_range}"
        if op == "sheets.read":
            return await self.api("GET", path)
        append = op == "sheets.append"
        return await self.api(
            "POST" if append else "PUT",
            path + (":append" if append else ""),
            params={"valueInputOption": "RAW"},
            json={"values": p["values"]},
        )


class Microsoft(Adapter):
    name = "Microsoft Outlook / OneDrive"
    api_base = "https://graph.microsoft.com/v1.0/me"
    config_fields = ("tenant",)
    base_scopes = ("offline_access", "User.Read")
    note = "Delegated Microsoft Graph access. Pin an organization tenant or select consumers."
    operations = {
        "mail.list": read("List recent messages", "", "", "Mail.Read"),
        "mail.get": read("Read a message", "id", "", "Mail.Read"),
        "mail.send": write("Send a message", "to subject text", "", "Mail.Send"),
        "calendar.list": read("List events", "", "", "Calendars.Read"),
        "drive.list": read("List files", "", "", "Files.Read"),
        "drive.get": read("Read file metadata", "id", "", "Files.Read"),
        "drive.folder": write("Create a folder", "name", "", "Files.ReadWrite"),
    }

    def validate(self):
        super().validate()
        if self.record["boundary"] == "organization" and self.config.get("tenant", "").lower() in (
            "",
            "common",
            "organizations",
            "consumers",
        ):
            raise AdapterError("Pin a specific Microsoft tenant ID or domain")

    @property
    def authority(self):
        tenant = (
            component(self.config["tenant"])
            if self.record["boundary"] == "organization"
            else "consumers"
        )
        return "https://login.microsoftonline.com/" + tenant + "/oauth2/v2.0/"

    @property
    def authorize_url(self):
        return self.authority + "authorize"

    @property
    def token_url(self):
        return self.authority + "token"

    async def probe(self):
        user = await self.api("GET", "", params={"$select": "id,mail,userPrincipalName"})
        return user.get("mail") or user["userPrincipalName"]

    async def perform(self, op, p):
        self.check_operation(op, p)
        if op == "mail.send":
            await self.api(
                "POST",
                "/sendMail",
                json={
                    "message": {
                        "subject": p["subject"],
                        "body": {"contentType": "Text", "content": p["text"]},
                        "toRecipients": [{"emailAddress": {"address": recipient(p["to"])}}],
                    }
                },
            )
            return {"accepted": True}
        if op == "drive.folder":
            return await self.api(
                "POST",
                "/drive/root/children",
                json={"name": p["name"], "folder": {}, "@microsoft.graph.conflictBehavior": "fail"},
            )
        path = {
            "mail.list": "/messages",
            "mail.get": "/messages/",
            "calendar.list": "/events",
            "drive.list": "/drive/root/children",
            "drive.get": "/drive/items/",
        }[op]
        if "id" in p:
            path += component(p["id"])
        return await self.api("GET", path)
