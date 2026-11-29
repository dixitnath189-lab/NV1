NovaStream V1.1

Run python -m http.server 8000 and open http://localhost:8000. No .env.local needed.

ZokoAnime uses the MAL endpoint recovered from AniVerse V4. Add MAL IDs for content you have permission to stream to authorizedMalIds in sources.json. Set catalogueAuthorized to true only if you have permission for the entire catalogue. Existing direct URL mappings remain supported. Reload after changes. Provider availability and embedding permissions are not verified. Auto Next and Auto Skip Intro remain UI-only; autoplay is passed to the provider.
