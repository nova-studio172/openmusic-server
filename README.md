# openmusic-server

A personal [Openmusic](https://openmusic.cgdev.ca)-compatible server backed by
YouTube Music. It converts YouTube Music search/album/artist/explore data into
the JSON return types the Openmusic app reads, and playback resolves to the
YouTube audio ID.

Endpoints: `/status`, `/search`, `/quick`, `/album`, `/artist`, `/playback`,
`/exact`, `/explore`, `/playlistinfo`, `/playlisttracks` (playlist import is
currently a stub returning empty metadata).

IDs are persistent and stateless: TrackID is the YouTube videoId,
PlaybackID is videoId + `c`/`e`, AlbumID is the YouTube Music browseId,
ArtistID is the channelId.

## Run

```sh
docker build -t openmusic-server .
docker run -p 6969:6969 openmusic-server
```

Then add the server URL in the Openmusic app.

## Credits

- Server specification: [OatsCG/openmusic-Server-Specs](https://github.com/OatsCG/openmusic-Server-Specs) (MIT) — thank you, OatsCG.
- Residential egress pool: [erick-hj010/vpngate-auto-sub](https://github.com/erick-hj010/vpngate-auto-sub) (MIT) with [Mihomo](https://github.com/MetaCubeX/mihomo) — thank you.
- PO token generation: [bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) (GPL-3.0) — thank you, Brainicism.
- YouTube Music access: [ytmusicapi](https://github.com/sigma67/ytmusicapi) (MIT) — thank you, sigma67 and contributors.

For personal use. Content belongs to its respective owners; follow the
copyright laws of your country.
