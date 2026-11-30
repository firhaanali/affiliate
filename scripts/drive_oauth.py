from __future__ import annotations

from google_auth_oauthlib.flow import InstalledAppFlow

from scripts.youtube_oauth import _client_config
from affiliate.publish.drive_export import SCOPES


def main() -> None:
    flow = InstalledAppFlow.from_client_config(_client_config(), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    print("\n=== SUCCESS ===")
    print("Add this line to your .env:\n")
    print(f"DRIVE_REFRESH_TOKEN={creds.refresh_token}")


if __name__ == "__main__":
    main()
