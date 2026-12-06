"""Delegated, draft-only access to the Demo State e-Services portal (OAuth 2 + PKCE, contract section 4).

The backend holds the OAuth state and PKCE verifier, exchanges the code with the client secret, keeps only the
(encrypted) rotating refresh token and asks the portal for one-time delegate tickets. No citizen portal
password is ever seen or stored."""
