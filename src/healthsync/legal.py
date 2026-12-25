"""Copyright, disclaimer, Terms of Use and Privacy Policy text.

The web pages (/disclaimer, /terms, /privacy), the sign-up form and the AI assistant sign-in page all read
from here, and the docs pages docs/terms.md and docs/privacy-policy.md are generated from it:

    python -m healthsync.legal --write-docs

tests/test_legal.py fails if the committed docs and this file disagree.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

COMPANY = "Green Mountain Systems AI Inc."
SUPPORT_EMAIL = "support@greenmountainsystems.ai"
PRIVACY_EMAIL = "privacy@greenmountainsystems.ai"
SECURITY_EMAIL = "security@greenmountainsystems.ai"
SHORT_NAME = "GMS"
COPYRIGHT = f"© 2026 {COMPANY}"
REPO_URL = "https://github.com/mobtownlabs/healthsync"

# Shown on both documents. Bump TERMS_VERSION whenever the Terms or the Privacy Policy change in
# substance; each account records the version it accepted (users.terms_version).
EFFECTIVE_DATE = "December 24, 2026"
TERMS_VERSION = "2026-12-24.1"

DISCLAIMER_SHORT = (
    f"healthsync is open-source software provided as is. {COMPANY} does not guarantee the security or "
    "privacy of your data and makes no claim of HIPAA or other privacy-law compliance. Do not assume your "
    "health data is safe here. You use it at your own risk."
)

# Paragraphs of the full disclaimer, for the /disclaimer page.
DISCLAIMER = [
    "healthsync is open-source software. It is provided “as is” and “as available”, without "
    "warranty of any kind, express or implied, including any warranty of merchantability, fitness for a "
    "particular purpose, security or non-infringement.",
    f"{COMPANY} does not guarantee the security, confidentiality, integrity or availability of any data "
    "stored in or processed by healthsync, on this server or any other. Software has bugs, servers can be "
    "misconfigured or breached, and data can be lost or exposed.",
    f"{COMPANY} makes no representation that healthsync, or any server running it, complies with HIPAA, "
    "GDPR or any other privacy, security or data-protection law or standard. healthsync is not offered as a "
    "covered entity or business associate service, and no business associate agreement is available.",
    "Do not assume that your private health information is safe in healthsync. Store only what you are "
    "willing to risk, and keep your own copies of anything important.",
    "healthsync is not a medical device and does not provide medical advice, diagnosis or treatment. "
    "Healthy ranges and estimates are for general context only. Talk to a qualified clinician about your health.",
    f"You use healthsync, and any server running it, entirely at your own risk. To the fullest extent "
    f"permitted by law, {COMPANY} is not liable for any loss, disclosure, corruption or misuse of data, or "
    "for any direct, indirect, incidental or consequential damages arising from use of healthsync.",
]

# The statement next to the sign-up checkbox. The form puts links to the Terms of Use, the Privacy
# Policy and the disclaimer in front of it.
ACCEPT_LABEL = (
    f"I understand that {COMPANY} does not guarantee the security or privacy of my data or any HIPAA or "
    "privacy-law compliance, that healthsync is not medical advice, and that I use it at my own risk."
)

_C, _S = COMPANY, SHORT_NAME

# ---------------------------------------------------------------------------------------- Terms of Use

# Each section is (heading, paragraphs). A paragraph that is a list of strings is a bulleted list.
Section = tuple[str, list]

TERMS: list[Section] = [
    ("Agreement to these terms", [
        f"These Terms of Use are an agreement between you and {_C} (“{_S}”, “we” or “us”). They cover the "
        f"healthsync server that {_S} runs (the “Service”) and the healthsync software "
        f"published at {REPO_URL} (the “Software”).",
        "By creating an account, ticking the acceptance box, signing in, connecting an AI assistant such as Claude or otherwise using "
        "the Service, you agree to these terms. The Privacy Policy and the Disclaimer are part of these terms. "
        "If you do not agree, do not use the Service.",
        "The Software is also licensed under the PolyForm Noncommercial License 1.0.0. That license governs "
        "copying, changing and sharing the code. These terms add to it and do not replace it. Where the two "
        "conflict about the code itself, the license controls.",
    ]),
    ("Who may use the Service", [
        "You must be at least 18 years old. Anyone who meets that age may create an account, and an account "
        "is personal to you. We may close sign-up, or an account, at any time.",
        "You may use the Service only to keep and look at your own health data, for your own personal and "
        "noncommercial purposes. Give accurate account details, keep your password secret, and tell us at "
        f"{SECURITY_EMAIL} if you think someone else has used your account. You are responsible for everything "
        "done through your account, including by any AI assistant or other tool you connect to it.",
    ]),
    ("Not medical advice and not a medical device", [
        "healthsync is not a medical device and does not provide medical advice, diagnosis or treatment. It is "
        "not meant for diagnosing, treating, monitoring or preventing any disease or condition, or for "
        "deciding on a medicine or a dose. Do not use it in an emergency. Call your local emergency number.",
        "Healthy ranges, reference zones, nutrition estimates, food groupings and anything Claude or another AI "
        "says about your data are for general context only. They can be wrong. Readings from devices, "
        "uploads and other services can be wrong, late, missing or duplicated. Talk to a qualified clinician "
        "before making any decision about your health, and never ignore or delay professional advice because "
        "of something you saw in healthsync.",
    ]),
    ("Provided as is", [
        "The Service and the Software are provided “as is” and “as available”, with all faults and without "
        f"warranty of any kind. To the fullest extent permitted by law, {_S} disclaims every warranty, "
        "express, implied or statutory, including any warranty of merchantability, fitness for a particular "
        "purpose, title, non-infringement, accuracy, security, quiet enjoyment and any warranty arising from "
        "a course of dealing or usage of trade.",
        f"{_S} does not promise that the Service will be available, uninterrupted, timely, secure or free of "
        "errors, bugs or harmful components, that any data will be accurate, complete or preserved, or that "
        "any problem will be fixed. No advice or information from GMS, written or spoken, creates any warranty.",
        "Some places do not allow certain warranties to be excluded. In those places the exclusions above "
        "apply to the fullest extent the law allows.",
    ]),
    ("No guarantee of security or privacy", [
        f"{_S} does not guarantee the security, confidentiality, integrity or availability of any data you "
        "store in or send through the Service or the Software. The security measures described in the Privacy "
        "Policy and the documentation are efforts, not promises. Software has bugs, servers can be "
        "misconfigured, attacked or breached, people make mistakes, and the services healthsync depends on can "
        "fail. Your data can be lost, corrupted, exposed or seen by people you did not intend.",
        f"To the fullest extent permitted by law, {_S} is not liable for any data breach, or for any "
        "unauthorized access to, use, alteration, loss, destruction or disclosure of any data, whatever the "
        f"cause. That includes software defects, misconfiguration, the acts of hackers or other third parties, "
        f"failures of service providers, and the negligence of {_S} or the people who work with it.",
        "Do not assume that your private health information is safe in healthsync. Store only what you are "
        "willing to risk being exposed.",
    ]),
    ("No representation of legal compliance", [
        f"{_S} makes no representation that the Service, the Software or any server running it complies with "
        "the Health Insurance Portability and Accountability Act (HIPAA), the HITECH Act, the EU or UK General "
        "Data Protection Regulation (GDPR), the California Consumer Privacy Act as amended by the California "
        "Privacy Rights Act (CCPA/CPRA), state consumer health data laws such as Washington’s My Health My "
        "Data Act, or any other law, regulation or standard about privacy, security, health information or "
        "data protection.",
        f"{_S} is not a HIPAA covered entity or business associate in providing the Service, does not offer "
        "the Service as one, and will not sign a business associate agreement. Data in healthsync is not "
        "protected health information held for a healthcare provider or health plan, and HIPAA’s protections "
        "should not be assumed to apply to it.",
    ]),
    ("Your responsibilities", [
        "You alone are responsible for your own compliance with every law that applies to you, for the data "
        "you put into the Service, for having the right to put it there, and for any use you make of health "
        "data, including any data about another person and any decision you make based on the Service.",
        "You must not use the Service or the Software to:",
        ["store or process another person’s health information without that person’s clear consent;",
        "provide healthcare, health coaching, clinical research, insurance, employment screening or any other "
        "service that is regulated or done for other people, or store data you hold for such a service;",
        "break any law, or any term of a third-party service you connect, such as Oura, Garmin, Dexcom, Abbott or "
        "Anthropic;",
        "get into another person’s account or data, get around any security or usage limit, test the security "
        "of the Service without permission, or overload or disrupt it;",
        "resell the Service or use it for any commercial purpose."],
        "Some connections, such as Garmin blood pressure, sign in to the provider in a way it does not officially "
        "support. Using them is your choice and your risk. The provider may change or block them, or act "
        "against your account with it.",
        f"Please report security problems privately to {SECURITY_EMAIL} or through “Report a vulnerability” "
        "on the GitHub repository, rather than by testing the Service or opening a public issue.",
    ]),
    ("Assumption of risk", [
        "You use the Service and the Software entirely at your own risk. You understand that health data is "
        "sensitive, and that its loss or exposure could harm you, for example in employment, insurance, "
        "relationships or reputation, and could not be undone. You choose what to connect and upload, "
        "knowing those risks, and you accept them.",
    ]),
    ("Your data and your copies", [
        f"You keep whatever rights you have in your data. You let {_S} store, copy, process and send it as "
        "needed to run the Service for you, as described in the Privacy Policy.",
        f"Keep your own copies of anything that matters to you. {_S} has no duty to store, back up or return "
        "any data. Backups exist to help run the Service, not to keep your data for you. You can download "
        "your data at any time on the Profile page while your account exists.",
    ]),
    ("Third-party services", [
        "The Service works with services run by other companies, including Oura, Garmin, Dexcom, Abbott (FreeStyle Libre), Anthropic "
        "(Claude and the Anthropic API), Amazon Web Services, GitHub, Google and Apple (for example through your "
        "browser, phone, email or app accounts), and the company behind any other AI assistant you connect, such "
        "as OpenAI (ChatGPT), Google (Gemini), xAI (Grok) or Meta (Muse). Each is governed by its own terms and privacy policy, between "
        f"you and that company. {_S} does not control them and is not responsible for what they do, how they "
        "handle your data, whether they are available, or any change they make that stops healthsync working.",
        "Anything you send to an AI assistant through the healthsync connector, and anything it says back, is "
        "governed by your agreement with the company that runs that assistant and your account’s settings there. Meal descriptions and "
        "photos sent to Anthropic for meal help go under our agreement with Anthropic, as the Privacy Policy "
        "describes.",
    ]),
    ("Servers run by others", [
        "The Software is open source, so anyone can run their own healthsync server. Whoever runs a server is "
        f"solely responsible for it, including its security, its legal compliance and its terms with its own "
        f"users. {_S} does not operate, control or monitor any server it does not run, makes no promise about "
        "any of them, and is not responsible or liable for them or for any data on them.",
        f"The disclaimers, limits of liability and indemnity in these terms protect {_S} for any use of the "
        "Software, wherever it runs, to the fullest extent permitted by law.",
    ]),
    ("Suspension and termination", [
        f"{_S} may change, suspend, limit or stop the Service, or suspend or close any account and delete its "
        "data, at any time, for any reason or for no reason, with or without notice. "
        f"{_S} has no liability to you for doing so.",
        "You can stop using the Service at any time and delete your account on the Profile page. The parts of "
        "these terms that by their nature should last after your use ends will last, including the sections "
        "on warranties, security, compliance, your responsibilities, assumption of risk, limitation of "
        "liability and indemnification.",
    ]),
    ("Limitation of liability", [
        f"To the fullest extent permitted by law, {_S} and its officers, directors, employees, contractors, "
        "agents, licensors and contributors (together, the “GMS Parties”) are not liable for any indirect, "
        "incidental, special, consequential, exemplary or punitive damages, or for any loss of data, privacy, "
        "profits, revenue, goodwill or business, or for any personal injury or health outcome, arising from "
        "or related to the Service, the Software or these terms. This applies whatever the legal theory, "
        "whether contract, tort (including negligence), strict liability, statute or anything else, and even "
        "if a GMS Party was told such damages were possible.",
        "To the fullest extent permitted by law, the total liability of the GMS Parties for all claims arising "
        "from or related to the Service, the Software or these terms is limited to the greater of zero dollars "
        f"(US $0) and the amount you paid {_S} for the Service in the 12 months before the event giving rise "
        f"to the claim. You pay {_S} nothing for the Service, so that amount is zero.",
        "Some places do not allow some of these limits. In those places the GMS Parties’ liability is limited "
        "to the smallest amount the law allows. These limits are an essential part of the bargain between you "
        f"and {_S}, and they apply even if a remedy fails of its essential purpose.",
    ]),
    ("Indemnification", [
        f"To the fullest extent permitted by law, you will defend, indemnify and hold harmless the GMS Parties "
        "from and against every claim, demand, loss, liability, damage, fine, penalty, cost and expense "
        "(including reasonable lawyers’ fees) arising from or related to your use of the Service or the "
        "Software, the data you put into or send through them (including any data about another person), any "
        "server you run, your violation of these terms, or your violation of any law or anyone else’s rights "
        f"or terms. {_S} may take control of the defense of any such claim, and you will cooperate with it.",
    ]),
    ("Changes to these terms", [
        f"{_S} may change these terms. The updated terms will be posted on the Service and in the "
        "documentation with a new effective date, and a notice will appear on the Service. Changes take effect "
        "when posted unless the notice says otherwise. If you keep using the Service after that, you accept "
        "the changed terms. If you do not accept them, stop using the Service and delete your account.",
    ]),
    ("General", [
        "These terms, together with the Privacy Policy and the Disclaimer (and, for the code itself, the "
        f"software license), are the entire agreement between you and {_S} about the Service and the Software, "
        "and they replace any earlier understanding about them.",
        "If any part of these terms is found unenforceable, it will be enforced to the fullest extent possible "
        "and the rest of these terms stays in effect. If GMS does not enforce a part of these terms, that is "
        f"not a waiver of it. You may not transfer these terms or your account. {_S} may transfer them, "
        "including as part of a merger, acquisition or sale of assets. Headings are for convenience only.",
    ]),
    ("Contact", [
        f"For questions about these terms, email {SUPPORT_EMAIL}. For anything about your data or privacy, email "
        f"{PRIVACY_EMAIL}. You can also open an issue on the GitHub repository at {REPO_URL}, but do not put health "
        "information or other personal details in a public issue.",
    ]),
]

# ------------------------------------------------------------------------------------- Privacy Policy

PRIVACY: list[Section] = [
    ("Who we are", [
        f"{_C} (“{_S}”, “we” or “us”) runs a healthsync server (the “Service”). This "
        "policy describes what that Service collects, why, where it goes and how long it is kept.",
        "If you use a healthsync server run by someone else, that server’s operator decides how your data is "
        f"handled, and this policy does not apply to it. {_S} has no access to, or responsibility for, servers "
        "it does not run.",
        "In short, we collect what you give the Service and what you connect it to, we use it only to provide "
        "the Service to you, and we never sell it or use it for advertising.",
    ]),
    ("What we collect", [
        "Account details. Your email, name, password (stored only as a scrypt hash), time zone, and the profile "
        "details you choose to add, such as sex, birth date, height, the medications you list and other names "
        "for them. Also who invited you, if someone did, and when you accepted the terms and which version.",
        "Health data from the services you connect. From Oura and Garmin, for example sleep, readiness, "
        "activity, workouts, heart rate, heart rate variability, blood oxygen, VO2 max, weight, body "
        "composition and blood pressure. We keep both the records each service returns and the tables built "
        "from them.",
        "Health data you upload or enter. Dexcom Clarity exports (glucose readings, meals and events), lab "
        "results, medication doses, blood pressure readings, the visit details, questions, symptoms, goals and "
        "lab requests you add to a visit report, and anything you or an AI assistant add through the connector. The "
        "uploaded files themselves are kept too.",
        "Data the Service works out from yours, such as food tags, food groups and estimated nutrition for "
        "your meals.",
        "Connection credentials. Sign-in tokens for Oura, your Garmin API key and the tokens it is exchanged "
        "for, your Garmin Connect session if you connect blood pressure, and AI assistant connector sign-ins (stored "
        "only as hashes). Your Garmin password is passed to Garmin to sign in and is never stored.",
        "Logs. Like most websites, the servers record the network address, time, requested page and browser "
        "details of requests, and the results and errors of each sync. Failed sign-in attempts are counted by "
        "email and network address to slow down password guessing.",
        "If someone invites you by email, your email address is stored with the invite. When you create an "
        "account yourself, your email is used to send you a code that confirms it. What you typed is kept until "
        "you enter the code, and deleted within a day if you never do.",
        "Meal help. For each request to describe a photo, read a sentence, or estimate or group a meal, we keep "
        "a count of requests and of the amount of text processed, per day. Never what was sent.",
    ]),
    ("How we use it", [
        "We use your data only to provide the Service to you. That means storing it, syncing it, showing it "
        "in charts, answering the AI assistants you connect, grouping your meals into foods, sending "
        "sign-up codes, invite and password reset emails, and keeping the Service running, secure and fixed.",
        f"We do not sell or rent your data, share it for advertising, show ads, or build marketing profiles. "
        f"{_S} does not use your data to train AI models. People who run the Service for {_S} can technically "
        "reach the database, and they look at personal data only when it is needed to operate, fix or secure "
        "the Service, or when the law requires it.",
        "We may disclose data if we believe in good faith that the law, a court order or other legal process "
        f"requires it, or to protect the rights, property or safety of {_S}, its users or others. If {_S} is "
        "merged, acquired or sells its assets, data may be transferred with the Service, and this policy will "
        "continue to apply to it.",
    ]),
    ("Where it is stored and who processes it", [
        "Your data is handled by these services:",
        ["Amazon Web Services, in the United States. The database is on an AWS server with an encrypted disk. "
        "Uploaded files and nightly database backups are in a private, encrypted S3 bucket. Tokens and API keys "
        "are stored as encrypted SSM SecureString parameters, kept separately for each account. Sign-up codes, "
        "invites, password reset links and sign-in notices are emailed through Amazon SES and carry only the "
        "code, the link or the notice.",
        "Anthropic, under our agreement with it. Meal descriptions, and any carb count you logged with a meal, are "
        "sent to group meals into foods and estimate nutrition. No dates, glucose readings, names or other "
        "data go with them. If you choose to have a meal described from a photo, the photo is sent too, after "
        "its location and other metadata are removed. Anything visible in the photo is part of what is sent. The "
        "Service does not store the photo, and it keeps the description only if you save the meal. Our "
        "agreement with Anthropic governs how it handles what it receives. If what you type or say for a meal "
        "in the app names a time or several meals, those words are sent as you wrote them, so that the meals "
        "and times can be filled in for you to check.",
        "The AI assistants you connect, such as Claude, ChatGPT, Gemini, Grok or Meta Muse, when you use the "
        "connector. Whatever the healthsync tools return for your questions goes to that assistant. That is "
        "governed by your account with the company that runs it and its data settings.",
        "Oura and Garmin. Only the requests needed to fetch your data, signed with your own credentials.",
        "Abbott, if you connect FreeStyle Libre. The Service signs in to LibreLinkUp, Abbott's app for caregivers, "
        "with the LibreLinkUp account you give it, and reads the glucose readings shared with that account every 5 "
        "minutes. Your LibreLinkUp password is sent to Abbott once to sign in and is never stored. Abbott has not "
        "published this way of reading the data, so it may stop working if Abbott changes it.",
        "GitHub. The code and the documentation site (GitHub Pages) are hosted on GitHub. No health data is "
        "stored there. Issues you open on the repository are public.",
        "Dexcom data reaches the Service only in the files you export from Clarity and upload yourself."],
    ]),
    ("How long we keep it", [
        "Your data is kept for as long as your account exists, unless you delete it sooner. Uploaded files are "
        "kept with every stored version. Nightly backups are kept for 120 days. Logs are kept only as long as "
        "they are needed to run, secure and troubleshoot the Service. Unused invites and reset links expire.",
    ]),
    ("Downloading and deleting your data", [
        "On the Profile page you can download everything the Service stores for you, as a zip of spreadsheet "
        "files plus your profile.",
        "Also on the Profile page you can delete your account. That removes your rows in every table, your "
        "uploaded files (every stored version), your tokens, AI assistants’ access, and your database "
        "views. It cannot be undone. Copies in nightly backups remain for up to 120 days and are then gone.",
        "Deleting your account does not delete copies held by other services, such as your chats with AI assistants, your "
        "Anthropic account, Oura, Garmin, Dexcom or Abbott. Manage those with each service. You can also remove "
        "healthsync’s access in your Oura, Garmin and AI assistant settings.",
    ]),
    ("Security", [
        "The Service tries to protect your data. Accounts made on the sign-up page confirm their email first, passwords are hashed, every database "
        "query is limited to the signed-in person, the SQL tool AI assistants can use is read-only and sees only your "
        "own rows, forms are protected against forgery, repeated wrong passwords are slowed, and data is "
        "encrypted on disk and in transit.",
        "These are efforts, not guarantees. No system is perfectly secure, and the Service may be breached, "
        f"misconfigured or fail. As the Terms of Use explain, {_S} does not guarantee the security of your "
        "data and is not liable for any breach, unauthorized access, loss or disclosure. If the law requires "
        "us to tell you about a breach, we will do so as the law requires.",
    ]),
    ("HIPAA and other laws", [
        f"{_S} is not a HIPAA covered entity or business associate in providing the Service, and will not sign "
        "a business associate agreement. Data in the Service should not be assumed to be protected by HIPAA.",
        f"{_S} makes no representation that the Service complies with HIPAA, the HITECH Act, GDPR, CCPA/CPRA, "
        "Washington’s My Health My Data Act, other state health or consumer privacy laws, or any other law. "
        "Depending on where you live, you may have rights over your data under local law. You can download "
        "and delete your data yourself at any time, and you can contact us about any other request.",
    ]),
    ("Cookies and tracking", [
        "The Service sets one cookie, a signed session cookie that keeps you signed in for up to 14 days and "
        "protects forms. It has no other purpose. There are no analytics, advertising or tracking cookies, and "
        "no third-party scripts on the Service.",
        "The documentation site is hosted on GitHub Pages, and GitHub may log visits to it under its own "
        "privacy policy.",
    ]),
    ("Children", [
        "The Service is only for people 18 or older. We do not knowingly collect data from anyone younger. If "
        "we learn that we have, we will delete it.",
    ]),
    ("Changes to this policy", [
        "We may change this policy. The updated policy will be posted on the Service and in the documentation "
        "with a new effective date, and a notice will appear on the Service. If you keep using the Service "
        "after a change takes effect, the updated policy applies to you.",
    ]),
    ("Contact", [
        f"For questions about this policy or your data, or to ask us to do something with your data that the "
        f"Profile page does not, email {PRIVACY_EMAIL}. For help using the Service, email {SUPPORT_EMAIL}. Report "
        f"security problems privately to {SECURITY_EMAIL} or through “Report a vulnerability” on the GitHub "
        f"repository at {REPO_URL}. Do not put health information or other personal details in a public issue.",
    ]),
]

DOCS = {
    "terms.md": ("Terms of Use", 10, TERMS),
    "privacy-policy.md": ("Privacy Policy", 11, PRIVACY),
}


def _md_links(text: str) -> str:
    return re.sub(r"(https://[^\s,]+?)(?=[.,]?(\s|$))", r"<\1>", text)


def docs_markdown() -> dict[str, str]:
    """The docs pages, as {filename: markdown}."""
    pages = {}
    for name, (title, order, sections) in DOCS.items():
        lines = ["---", f"title: {title}", f"nav_order: {order}", "---", "", f"# {title}", "",
                 f"Effective {EFFECTIVE_DATE}. Version {TERMS_VERSION}.", "",
                 "<!-- Generated from src/healthsync/legal.py by `python -m healthsync.legal --write-docs`. "
                 "Edit that file, not this one. -->", ""]
        for heading, paragraphs in sections:
            lines += [f"## {heading}", ""]
            for para in paragraphs:
                if isinstance(para, list):
                    lines += [f"- {_md_links(item)}" for item in para] + [""]
                else:
                    lines += [_md_links(para), ""]
        lines.append(f"{COPYRIGHT}")
        pages[name] = "\n".join(lines) + "\n"
    return pages


def write_docs(docs_dir: Path | None = None) -> list[Path]:
    docs_dir = docs_dir or Path(__file__).resolve().parents[2] / "docs"
    written = []
    for name, text in docs_markdown().items():
        path = docs_dir / name
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


if __name__ == "__main__":
    if sys.argv[1:] != ["--write-docs"]:
        sys.exit("usage: python -m healthsync.legal --write-docs")
    for p in write_docs():
        print(f"wrote {p}")
