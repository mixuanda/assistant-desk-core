"""Official user-delegated Google and Microsoft APIs with operation-selected scopes."""

import base64
import binascii
import re
import secrets
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr
from urllib.parse import quote

from ..security import digest, json_text, now
from .base import Adapter, AdapterError, component, read, request, write

GOOGLE = "https://www.googleapis.com/auth/"
DRIVE = GOOGLE + "drive.file"
GMAIL = GOOGLE + "gmail.readonly"
META = GOOGLE + "gmail.metadata"
CAL = GOOGLE + "calendar.events"
LIBRARY_SCOPES = {
    "drive.list": GOOGLE + "drive.metadata.readonly",
    "drive.get": GOOGLE + "drive.metadata.readonly",
    "drive.revisions": GOOGLE + "drive.metadata.readonly",
    "drive.text": GOOGLE + "drive.readonly",
    "docs.text": GOOGLE + "documents.readonly",
    "docs.get": GOOGLE + "documents.readonly",
    "sheets.info": GOOGLE + "spreadsheets.readonly",
    "sheets.read": GOOGLE + "spreadsheets.readonly",
}


def recipient(address):
    if (
        not isinstance(address, str)
        or not re.fullmatch(r'[^\s<>@,;:"]+@[^\s<>@,;:"]+', address)
        or parseaddr(address)[1] != address
    ):
        raise AdapterError("Specify one recipient email address without display name")
    return address


def message_text(message):
    """Return plain-text MIME parts only. Skip attached messages, files and HTML."""

    def parts(part):
        if part.get("filename") or part.get("body", {}).get("attachmentId"):
            return
        mime = part.get("mimeType", "").lower()
        if mime == "text/plain":
            data = part.get("body", {}).get("data", "")
            try:
                yield base64.b64decode(
                    data + "=" * (-len(data) % 4), altchars=b"-_", validate=True
                ).decode("utf-8", errors="replace")
            except (ValueError, binascii.Error):
                raise AdapterError("The message contained invalid body data.") from None
        elif mime.startswith("multipart/"):
            for child in part.get("parts", []):
                yield from parts(child)

    payload = message.get("payload", {})
    selected = [
        h
        for h in payload.get("headers", [])
        if h.get("name", "").casefold() in {"subject", "date", "from", "to"}
    ]
    return {
        "id": message["id"],
        "threadId": message.get("threadId"),
        "headers": selected,
        "text": "\n".join(parts(payload)),
    }


def interval(p):
    start, end = moment(p["start"]), moment(p["end"])
    if start >= end:
        raise AdapterError("Supply ordered ISO-8601 dates with time zones")
    return {"start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}


def moment(value):
    try:
        date = datetime.fromisoformat(value)
    except ValueError:
        raise AdapterError("Use ISO-8601 timestamps with time zones") from None
    if not date.tzinfo:
        raise AdapterError("Supply an explicit time zone")
    return date


def document_text(document, tab_id=None):
    """Read body text in document order, including nested tabs, tables and contents."""

    def body(elements):
        for element in elements:
            for part in element.get("paragraph", {}).get("elements", []):
                yield part.get("textRun", {}).get("content", "")
            for row in element.get("table", {}).get("tableRows", []):
                for cell in row.get("tableCells", []):
                    yield from body(cell.get("content", []))
            if "tableOfContents" in element:
                yield from body(element["tableOfContents"].get("content", []))

    def tabs(items):
        for item in items:
            if not tab_id or item["tabId"] == tab_id:
                parts = item.get("documentTab", {}).get("body", {}).get("content", [])
                yield {"tabId": item["tabId"], "title": item.get("title"), "text": "".join(body(parts))}
            yield from tabs(item.get("childTabs", []))

    result = list(tabs(document.get("tabs", [])))
    if not result:
        raise AdapterError("No matching document tab. Check the document and tab ID.")
    return {"documentId": document["documentId"], "title": document.get("title"), "tabs": result}


class Google(Adapter):
    name = "Google Workspace / personal Google"
    config_fields = ("domain", "file_access", "oauth_use")
    authorize_url = "https://accounts.google.com/o/oauth2/v2/auth"
    token_url = "https://oauth2.googleapis.com/token"
    base_scopes = ("openid", "email")
    note = "Google OAuth is independent of AI sign-in. Pin the account and verify the Workspace domain."
    operations = {
        "gmail.profile": read("Check mailbox identity and counts", "", "", META),
        "gmail.inbox": read("List inbox message IDs", "", "page", META),
        "gmail.list": read("Search messages", "", "query page", GMAIL),
        "gmail.metadata": read("Read subject, sender and date", "id", "", META),
        "gmail.text": read("Read plain-text message content", "id", "", GMAIL),
        "gmail.draft": write("Create an unsent draft", "to subject text", "", GOOGLE + "gmail.compose"),
        "gmail.get": read("Read a message", "id", "", GMAIL),
        "gmail.send": write("Send plain-text mail", "to subject text", "", GOOGLE + "gmail.send"),
        "drive.list": read("Find files by name or query", "", "query page", DRIVE),
        "drive.get": read("Read file metadata", "id", "", DRIVE),
        "drive.revisions": read("List available file revisions", "id", "page", DRIVE),
        "drive.text": read("Read a small UTF-8 text file", "id", "", DRIVE),
        "drive.upload": write("Upload a new plain-text file", "name text", "parent", DRIVE),
        "drive.update": write(
            "Replace an existing plain-text file by ID and version (exclusive editing only)",
            "id expected_version text",
            "conflict_mode",
            DRIVE,
        ),
        "drive.create": write("Create a file or folder", "name", "parent mime", DRIVE),
        "calendar.list": read(
            "List events in a time window", "", "calendar after before page", CAL + ".readonly"
        ),
        "calendar.get": read("Read an event", "id", "calendar", CAL + ".readonly"),
        "calendar.create": write("Schedule an event", "title start end", "description calendar", CAL),
        "calendar.update": write("Reschedule an event", "id start end", "calendar", CAL),
        "docs.create": write("Create a document", "title", "", DRIVE),
        "docs.get": read("Read a document", "id", "", DRIVE),
        "docs.text": read("Read text from document tabs", "id", "tab", DRIVE),
        "docs.append": write("Append to a document", "id text", "tab", DRIVE),
        "sheets.info": read("List spreadsheet tabs and dimensions", "id", "", DRIVE),
        "sheets.create": write("Create a spreadsheet", "title", "", DRIVE),
        "sheets.read": read("Read cells", "id range", "", DRIVE),
        "sheets.append": write("Append rows as literal values", "id range values", "", DRIVE),
        "sheets.update": write("Update cells as literal values", "id range values", "", DRIVE),
    }

    @classmethod
    def describe(cls):
        return {**super().describe(), "library_scopes": LIBRARY_SCOPES}

    def scopes(self):
        grants = set(self.base_scopes)
        existing = self.config.get("file_access") == "existing"
        for operation in self.config.get("operations", []):
            if existing and operation in LIBRARY_SCOPES:
                grants.add(LIBRARY_SCOPES[operation])
            else:
                grants.update(self.operations[operation].scopes)
        if GMAIL in grants:
            grants.discard(META)
        if CAL in grants:
            grants.discard(CAL + ".readonly")
        if GOOGLE + "drive.readonly" in grants:
            for narrower in ("drive.metadata.readonly", "documents.readonly", "spreadsheets.readonly"):
                grants.discard(GOOGLE + narrower)
        return sorted(grants)

    def validate(self):
        super().validate()
        if self.config.get("oauth_use", "interactive") not in {"interactive", "agent"}:
            raise AdapterError(
                "Choose a standard client for owner actions or an AI client for agent tools"
            )
        if not self.secrets["client_id"].strip() or not self.secrets["client_secret"].strip():
            raise AdapterError("Enter your Google web client ID and secret")
        if self.config.get("file_access", "selected") not in {"selected", "existing"}:
            raise AdapterError("Choose selected files or existing file reads")
        if self.record["boundary"] == "organization" and not self.config.get("domain"):
            raise AdapterError("Set the verified Google Workspace domain")
        if self.record["boundary"] == "personal" and self.config.get("domain"):
            raise AdapterError("Personal connections cannot specify a hosted domain")
        domain = self.config.get("domain")
        if domain and (
            len(domain) > 253
            or "." not in domain
            or any(
                not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in domain.split(".")
            )
        ):
            raise AdapterError("Supply the exact Workspace domain without a scheme or wildcard")
        if pin := self.config.get("expected_identity"):
            recipient(pin)

    def check_operation(self, operation, params):
        spec = super().check_operation(operation, params)
        for key in ("id", "calendar", "parent", "tab"):
            if key in params:
                component(params[key])
        if operation == "drive.update":
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,512}", params["id"]) or not re.fullmatch(
                r"[1-9][0-9]{0,19}", params["expected_version"]
            ):
                raise AdapterError(
                    "Supply the original Drive file ID and decimal version from drive.get"
                )
            if params.get("conflict_mode", "require_etag") not in {"require_etag", "single_writer"}:
                raise AdapterError("Choose require_etag or single_writer")
            if "\x00" in params["text"] or len(params["text"].encode()) > 128 * 1024:
                raise AdapterError("Provide up to 128 KiB of UTF-8 text without NUL bytes")
        if operation in {"gmail.send", "gmail.draft"}:
            recipient(params["to"])
            if any(c in params["subject"] for c in "\r\n"):
                raise AdapterError("Use a single-line subject")
        if operation in {"calendar.create", "calendar.update"}:
            interval(params)
        if operation == "calendar.list":
            start = moment(params["after"]) if "after" in params else None
            end = moment(params["before"]) if "before" in params else None
            if start and end and start >= end:
                raise AdapterError("The start of the calendar window must precede the end")
        if "range" in params and params["range"] in {".", ".."}:
            raise AdapterError("Invalid sheet range")
        if "values" in params and any(not row for row in params["values"]):
            raise AdapterError("Each spreadsheet row needs at least one cell")
        return spec

    def authorization(self):
        return {
            "access_type": "offline",
            "prompt": "consent select_account",
            **(
                {"login_hint": self.config["expected_identity"]}
                if self.config.get("expected_identity")
                else {}
            ),
            **({"hd": self.config["domain"]} if "domain" in self.config else {}),
        }

    @staticmethod
    def oauth_declined(error):
        return {
            "access_denied": (
                "Google authorization declined. If unexpected, check the app audience, "
                "test user list and Workspace policy."
            ),
            "admin_policy_enforced": (
                "Workspace policy blocked access. Ask your administrator to review the client ID "
                "and requested scopes."
            ),
            "org_internal": (
                "This Google app is internal. Choose a managed account in the project's organization."
            ),
            "invalid_scope": "Review the Google app's Data Access settings and requested permissions.",
            "redirect_uri_mismatch": (
                "Check the exact callback under Authorized redirect URIs on the Google web client."
            ),
        }.get(error, "Google authorization did not finish. Review the web client and try again.")

    def oauth_data(self, data):
        new = super().oauth_data(data)
        if not new.get("expires_in") or int(new["expires_in"]) <= 0:
            raise AdapterError("Google did not return a valid token lifetime.", auth=True)
        # Google only reports this for some time-limited grants. The access
        # token lifetime is independent and is never an estimate of this date.
        if "refresh_token_expires_in" in data:
            seconds = data["refresh_token_expires_in"]
            if not re.fullmatch(r"[1-9][0-9]{0,9}", str(seconds)):
                raise AdapterError("Google returned an invalid offline grant lifetime.", auth=True)
            new["renew_by"] = now() + int(seconds)
        if "scope" in new:
            self.check_scopes(new["scope"])
        return new

    def check_scopes(self, approved):
        # Google returns the canonical userinfo scope for the short email alias.
        granted = set((approved or "").split())
        if GOOGLE + "userinfo.email" in granted:
            granted.add("email")
        if CAL in granted:
            granted.add(CAL + ".readonly")
        if GMAIL in granted:
            granted.add(META)
        if not set(self.scopes()) <= granted:
            raise AdapterError(
                "Google granted only part of the requested access. Review permissions and authorize again.",
                auth=True,
            )

    async def probe(self):
        self.check_scopes(self.secrets.get("scope"))
        user = await self.api("GET", "https://openidconnect.googleapis.com/v1/userinfo")
        if user.get("email_verified") is not True or not user.get("email"):
            raise AdapterError("Expected a verified Google identity", auth=True)
        if self.record["boundary"] == "organization":
            if (user.get("hd") or "").lower() != self.config["domain"].lower():
                raise AdapterError("Wrong Workspace domain", auth=True)
        elif user.get("hd"):
            raise AdapterError("Select a personal account. Hosted domains are isolated.", auth=True)
        subject = user.get("sub")
        if not isinstance(subject, str) or not re.fullmatch(r"[\x21-\x7e]{1,255}", subject):
            raise AdapterError("Google returned no stable account identifier", auth=True)
        if self.secrets.get("google_subject", subject) != subject:
            raise AdapterError(
                "Google account identifier changed. Create a separate connection.", auth=True
            )
        self.secrets["google_subject"] = subject
        return recipient(user["email"])

    def service_checks(self, samples):
        """Only use explicitly enabled read methods. Limit Google responses to one field."""
        grants = self.config.get("operations", [])
        marker = "adc-check-" + secrets.token_hex(16)
        checks = []

        def add(op, url, field, expected, **params):
            checks.append((op, url, {"fields": field, **params}, field, expected))

        if "gmail.profile" in grants:
            add(
                "gmail.profile",
                "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                "emailAddress",
                self.record["identity"],
            )
        if "drive.list" in grants:
            add(
                "drive.list",
                "https://www.googleapis.com/drive/v3/files",
                "kind",
                "drive#fileList",
                q=f"name = '{marker}' and trashed = false",
                pageSize=1,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
        if "calendar.list" in grants:
            add(
                "calendar.list",
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                "kind",
                "calendar#events",
                q=marker,
                maxResults=1,
            )
        if samples.file_id:
            if "drive.get" not in grants:
                raise AdapterError("Choose a connection with Drive metadata access")
            add(
                "drive.get",
                "https://www.googleapis.com/drive/v3/files/" + component(samples.file_id),
                "id",
                samples.file_id,
                supportsAllDrives=True,
            )
        if samples.document_id:
            op = next((s for s in ("docs.get", "docs.text") if s in grants), None)
            if not op:
                raise AdapterError("Choose a connection with Docs read access")
            add(
                op,
                "https://docs.googleapis.com/v1/documents/" + component(samples.document_id),
                "documentId",
                samples.document_id,
            )
        if samples.spreadsheet_id:
            if "sheets.info" not in grants:
                raise AdapterError("Choose a connection with spreadsheet information access")
            add(
                "sheets.info",
                "https://sheets.googleapis.com/v4/spreadsheets/" + component(samples.spreadsheet_id),
                "spreadsheetId",
                samples.spreadsheet_id,
            )
        return checks

    async def check_service(self, check):
        op, url, params, field, expected = check
        if op not in self.config.get("operations", []) or self.operations[op].write:
            raise AdapterError("Read access required")
        value = await self.api("GET", url, params=params)
        actual = value.get(field) if isinstance(value, dict) else None
        if field == "emailAddress":
            if not isinstance(actual, str) or actual.casefold() != expected.casefold():
                raise AdapterError("Mailbox differs from the connected Google account", auth=True)
        elif actual != expected:
            raise AdapterError("Unexpected response. Check API availability and the test file.")

    async def replace_file(self, p):
        """Preflight only metadata. A provider receipt alone cannot confirm the result."""
        key = p["id"]
        path = "/drive/v3/files/" + component(key)
        url = "https://www.googleapis.com" + path
        fields = "id,mimeType,version,size,trashed,sha256Checksum"
        version = p["expected_version"]
        content = p["text"].encode()
        checksum = digest(content)
        try:
            current, etag = await self.api(
                "GET",
                url,
                params={
                    "fields": fields + ",capabilities(canEdit,canModifyContent)",
                    "supportsAllDrives": True,
                },
                with_etag=True,
            )
        except AdapterError as exc:
            raise AdapterError(
                "Drive preflight failed. No update sent. " + str(exc), auth=exc.auth
            ) from None
        if (
            not isinstance(current, dict)
            or current.get("id") != key
            or current.get("version") != version
        ):
            raise AdapterError(
                "Drive file or version changed. Read the file metadata and request fresh approval."
            )
        caps = current.get("capabilities")
        if (
            current.get("mimeType") != "text/plain"
            or current.get("trashed") is not False
            or not isinstance(caps, dict)
            or caps.get("canEdit") is not True
            or caps.get("canModifyContent") is not True
            or not re.fullmatch(r"[0-9]{1,20}", str(current.get("size")))
            or int(current["size"]) > 128 * 1024
        ):
            raise AdapterError("Choose an editable, untrashed plain-text file of at most 128 KiB.")
        # Drive v3 does not promise atomic compare-and-swap. Never silently
        # weaken a requested condition or retry a failed conditional request.
        headers = {**self.headers(), "Content-Type": "text/plain; charset=UTF-8"}
        if isinstance(etag, str) and re.fullmatch(r'"[!#-~]{1,512}"', etag):
            headers["If-Match"] = etag
        elif p.get("conflict_mode") != "single_writer":
            raise AdapterError(
                "Drive returned no strong ETag. No update sent. Review exclusive editing first."
            )
        receipt = await request(
            "PATCH",
            "https://www.googleapis.com/upload" + path,
            params={"uploadType": "media", "supportsAllDrives": True, "fields": fields},
            headers=headers,
            content=content,
        )
        message = "Drive update could not be confirmed. Reconcile the original file before trying again."
        try:
            actual = await self.api("GET", url, params={"fields": fields, "supportsAllDrives": True})
        except AdapterError as exc:
            raise AdapterError(message, auth=exc.auth, uncertain=True) from None
        if (
            not isinstance(receipt, dict)
            or not isinstance(actual, dict)
            or receipt.get("id") != key
            or actual.get("id") != key
            or receipt.get("version") != actual.get("version")
            or not isinstance(actual.get("version"), str)
            or not re.fullmatch(r"[1-9][0-9]{0,19}", actual["version"])
            or int(actual["version"]) <= int(version)
            or actual.get("trashed") is not False
            or actual.get("mimeType") != "text/plain"
            or actual.get("sha256Checksum") != checksum
            or receipt.get("sha256Checksum", checksum) != checksum
            or str(actual.get("size")) != str(len(content))
        ):
            raise AdapterError(message, uncertain=True)
        return {
            "id": key,
            "previous_version": version,
            "version": actual["version"],
            "sha256Checksum": checksum,
            "verified": True,
            "if_match_sent": "If-Match" in headers,
        }

    async def perform(self, op, p):
        self.check_operation(op, p)
        ident = component(p["id"]) if "id" in p else None
        page = {"pageToken": p["page"]} if p.get("page") else {}
        query = {"q": p["query"]} if p.get("query") else {}
        if op.startswith("gmail."):
            if op == "gmail.profile":
                account = await self.api("GET", "https://gmail.googleapis.com/gmail/v1/users/me/profile")
                if account.get("emailAddress", "").casefold() != self.record["identity"].casefold():
                    raise AdapterError("Mailbox differs from the connected Google account", auth=True)
                return {
                    key: account.get(key) for key in ("emailAddress", "messagesTotal", "threadsTotal")
                }
            path = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
            if op == "gmail.inbox":
                return await self.api(
                    "GET",
                    path,
                    params={"labelIds": "INBOX", "maxResults": 25, **page},
                )
            if op == "gmail.list":
                return await self.api("GET", path, params={"maxResults": 25, **query, **page})
            if op in {"gmail.get", "gmail.text"}:
                message = await self.api("GET", path + "/" + ident, params={"format": "full"})
                return message_text(message) if op == "gmail.text" else message
            if op == "gmail.metadata":
                return await self.api(
                    "GET",
                    path + "/" + ident,
                    params={
                        "format": "metadata",
                        "metadataHeaders": ["Subject", "From", "Date"],
                        "fields": "id,threadId,payload(headers)",
                    },
                )
            mail = EmailMessage()
            mail["To"] = recipient(p["to"])
            mail["From"] = self.record["identity"]
            mail["Subject"] = p["subject"]
            mail.set_content(p["text"])
            raw = base64.urlsafe_b64encode(mail.as_bytes()).decode()
            if op == "gmail.draft":
                return await self.api(
                    "POST",
                    "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                    json={"message": {"raw": raw}},
                )
            return await self.api("POST", path + "/send", json={"raw": raw})
        if op == "drive.update":
            return await self.replace_file(p)
        if op.startswith("drive."):
            path = "https://www.googleapis.com/drive/v3/files"
            fields = "id,name,mimeType,webViewLink,modifiedTime,parents,driveId,version"
            if op == "drive.list":
                return await self.api(
                    "GET",
                    path,
                    params={
                        "pageSize": 25,
                        "fields": f"nextPageToken,files({fields})",
                        "includeItemsFromAllDrives": True,
                        "supportsAllDrives": True,
                        **page,
                        **query,
                    },
                )
            if op == "drive.get":
                return await self.api(
                    "GET", path + "/" + ident, params={"fields": fields, "supportsAllDrives": True}
                )
            if op == "drive.revisions":
                return await self.api(
                    "GET",
                    path + "/" + ident + "/revisions",
                    params={
                        "pageSize": 25,
                        "fields": "nextPageToken,revisions(id,modifiedTime,mimeType,lastModifyingUser(displayName))",
                        **page,
                    },
                )
            if op == "drive.text":
                return await self.api(
                    "GET",
                    path + "/" + ident,
                    params={"alt": "media", "supportsAllDrives": True},
                    plain_text=True,
                )
            data = {"name": p["name"], "mimeType": p.get("mime", "text/plain")}
            if "parent" in p:
                data["parents"] = [p["parent"]]
            if op == "drive.upload":
                boundary = "adc-" + secrets.token_hex(16)
                content = (
                    f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                    + json_text(data)
                    + f"\r\n--{boundary}\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n"
                    + p["text"]
                    + f"\r\n--{boundary}--\r\n"
                )
                return await request(
                    "POST",
                    "https://www.googleapis.com/upload/drive/v3/files",
                    params={"uploadType": "multipart", "fields": fields, "supportsAllDrives": True},
                    headers={
                        **self.headers(),
                        "Content-Type": "multipart/related; boundary=" + boundary,
                    },
                    content=content.encode(),
                )
            return await self.api(
                "POST", path, params={"fields": fields, "supportsAllDrives": True}, json=data
            )
        if op.startswith("calendar."):
            calendar = component(p.get("calendar", "primary"))
            path = f"https://www.googleapis.com/calendar/v3/calendars/{calendar}/events"
            if op == "calendar.list":
                window = {
                    name: moment(p[k]).isoformat()
                    for k, name in (("after", "timeMin"), ("before", "timeMax"))
                    if k in p
                }
                return await self.api(
                    "GET",
                    path,
                    params={
                        "maxResults": 25,
                        "singleEvents": True,
                        "orderBy": "startTime",
                        **page,
                        **window,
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
            if op == "docs.text":
                document = await self.api("GET", path + "/" + ident, params={"includeTabsContent": True})
                return document_text(document, p.get("tab"))
            if op == "docs.create":
                return await self.api("POST", path, json={"title": p["title"]})
            return await self.api(
                "POST",
                path + "/" + ident + ":batchUpdate",
                json={
                    "requests": [
                        {
                            "insertText": {
                                "endOfSegmentLocation": {"tabId": p["tab"]} if p.get("tab") else {},
                                "text": p["text"],
                            }
                        }
                    ]
                },
            )
        path = "https://sheets.googleapis.com/v4/spreadsheets"
        if op == "sheets.create":
            return await self.api("POST", path, json={"properties": {"title": p["title"]}})
        if op == "sheets.info":
            return await self.api(
                "GET",
                path + "/" + ident,
                params={
                    "fields": "spreadsheetId,properties(title),sheets(properties(sheetId,title,gridProperties(rowCount,columnCount)))"
                },
            )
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
    config_fields = ("tenant", "oauth_use")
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
        if self.config.get("oauth_use", "interactive") not in {"interactive", "agent"}:
            raise AdapterError("Select an owner or agent application")
        if not self.secrets["client_id"].strip() or not self.secrets["client_secret"].strip():
            raise AdapterError("Enter the Microsoft web application ID and secret")
        tenant = self.config.get("tenant", "").lower()
        if self.record["boundary"] == "personal" and tenant:
            raise AdapterError("Personal Microsoft accounts use the consumers authority")
        if self.record["boundary"] == "organization" and not (
            re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", tenant)
            or (
                len(tenant) <= 253
                and "." in tenant
                and all(
                    re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in tenant.split(".")
                )
            )
        ):
            raise AdapterError("Pin a specific Microsoft tenant ID or domain")
        if tenant == "9188040d-6c67-4c5b-b112-36a304b66dad":
            raise AdapterError("The Microsoft consumer tenant cannot be used for an organization")
        if pin := self.config.get("expected_identity"):
            recipient(pin)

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

    def authorization(self):
        hint = self.config.get("expected_identity")
        return {"login_hint": hint} if hint else {"prompt": "select_account"}

    def check_scopes(self, scope):
        granted = {k.removeprefix("https://graph.microsoft.com/").lower() for k in (scope or "").split()}
        for broad, narrow in (
            ("files.readwrite", "files.read"),
            ("mail.readwrite", "mail.read"),
            ("calendars.readwrite", "calendars.read"),
        ):
            if broad in granted:
                granted.add(narrow)
        expected = {s.lower() for s in self.scopes() if s != "offline_access"}
        if not expected <= granted:
            raise AdapterError("Microsoft did not grant all required delegated permissions.", auth=True)

    def oauth_data(self, data):
        new = super().oauth_data(data)
        if not new.get("expires_in") or int(new["expires_in"]) <= 0:
            raise AdapterError("Microsoft did not return a valid token lifetime.", auth=True)
        self.check_scopes(new.get("scope"))
        return new

    async def probe(self):
        self.check_scopes(self.secrets.get("scope"))
        user = await self.api("GET", "", params={"$select": "id,mail,userPrincipalName"})
        subject = user.get("id")
        if not isinstance(subject, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", subject):
            raise AdapterError("Microsoft returned no stable account identifier", auth=True)
        if self.secrets.get("microsoft_subject", subject) != subject:
            raise AdapterError(
                "Microsoft account identifier changed. Use a separate connection.", auth=True
            )
        self.secrets["microsoft_subject"] = subject
        return recipient(user.get("mail") or user["userPrincipalName"])

    def service_checks(self, samples):
        if samples.file_id or samples.document_id or samples.spreadsheet_id:
            raise AdapterError("Microsoft list checks do not take sample file IDs")
        endpoints = {
            "mail.list": "/messages",
            "calendar.list": "/events",
            "drive.list": "/drive/root/children",
        }
        return [(op, path) for op, path in endpoints.items() if op in self.config.get("operations", [])]

    async def check_service(self, probe):
        op, path = probe
        self.check_operation(op, {})
        result = await self.api("GET", path, params={"$select": "id", "$top": 1})
        if not isinstance(result, dict) or not isinstance(result.get("value"), list):
            raise AdapterError("Microsoft returned an unexpected list response")

    def check_operation(self, operation, params):
        spec = super().check_operation(operation, params)
        if "id" in params:
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._~+=-]{0,1023}", params["id"]):
                raise AdapterError("Enter a valid Microsoft object ID")
        if operation == "mail.send":
            recipient(params["to"])
            if any(c in params["subject"] for c in "\r\n"):
                raise AdapterError("Use a single-line subject")
        if operation == "drive.folder" and (
            params["name"] in {".", ".."} or any(c in params["name"] for c in '<>:"/\\|?*\r\n')
        ):
            raise AdapterError("Enter a single folder name")
        return spec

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
            path += quote(p["id"], safe="")
        return await self.api("GET", path)
