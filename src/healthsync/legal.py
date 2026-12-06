"""Copyright and disclaimer text, shown on every page, at sign-up and in the docs."""

COMPANY = "Green Mountain Systems AI Inc."
COPYRIGHT = f"© 2026 {COMPANY}"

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

ACCEPT_LABEL = (
    f"I understand that {COMPANY} does not guarantee the security or privacy of my data or any HIPAA or "
    "privacy-law compliance, that healthsync is not medical advice, and that I use it at my own risk."
)
