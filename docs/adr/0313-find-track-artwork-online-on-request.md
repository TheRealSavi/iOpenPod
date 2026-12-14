# ADR-0313: Find Track artwork online only on request

- Status: Accepted
- Date: 2026-12-14

The Metadata Editor could only assign artwork from a Host image file. Users who
lack a local cover had to find, download, and choose one outside iOpenPod.

**Find Artwork Online…** sits beside **Choose Artwork…** and follows the same
enabled rules. It opens a search prefilled with the selection's shared Album and
Album Artist, or Artist when no Album Artist is set. A selection without one shared
Album starts with empty search text. Choosing **Find Artwork Online…** is the
explicit request: prefilled text is searched as soon as the dialog opens, and empty
text sends nothing until the user enters text and chooses **Search**. A request
contains only the search text plus fixed query options. Two public catalogs are
searched in order:

1. The iTunes Search API with `entity=album`. Each `artworkUrl100` asks Apple's
   image service for a 1200 × 1200 rendition, then 600 × 600, then the original.
2. MusicBrainz release search with `dismax=true`, keeping the first release of
   each of up to eight release groups from 25 rows, with the Cover Art Archive
   front image at 1200, 500, then 250 pixels. The default Lucene parser matched
   unfielded text against release titles only, so "Back in Black AC/DC" found
   albums titled "AC/DC". DisMax matches title and artist and treats `/`, quotes,
   and colons as text, so the search text is sent unescaped. One process-wide
   gate spaces MusicBrainz requests at least one second apart.

Requests reuse the bounded Podcast HTTP client: 20-second socket timeout,
60-second total deadline, HTTPS downgrade refusal, chunked reads that observe
cancellation, and a byte cap of 2 MiB for catalog responses. An allow-list
applies to every request, every redirect, and the final URL: HTTPS only, on
`itunes.apple.com`, `*.mzstatic.com`, `musicbrainz.org`, `coverartarchive.org`,
`archive.org`, and `*.archive.org`. An iTunes image URL from another host is
ignored. The User-Agent names the application and its public
project URL; it carries no personal data.

The search runs on the shared Qt thread pool and streams results into the dialog
as they arrive. **Stop**, a new search, or closing the dialog cancels it without
waiting: a request blocked in DNS or a socket finishes on its own, and its late
results are discarded. Each closed dialog is deleted with its downloaded images. Each download is
accepted only when it is a complete JPEG or PNG of at most 10 MiB, 8192 pixels per
side, and 32 megapixels. The grid shows each result's pixel size and source. A
failed catalog is named in the status line; when every catalog fails, the dialog
reports that search is unavailable.

The chosen bytes enter `ArtworkImportController` exactly like a Host file. They are
decoded and oriented with the same limits, cropped in the same dialog, and staged
through the same pending artwork edit. Online artwork therefore follows the same
iPod artwork rules and sizes. The downloaded file is never written to the Host.

## Consequences

- No new dependency. Catalog response shapes are covered by fixtures, and tests
  inject a fake transport rather than reaching the network.
- Each search downloads up to 16 images of about 1200 pixels to show real sizes
  and make a pick immediate. The dialog keeps only encoded bytes and small
  thumbnails.
- Apple, MusicBrainz, and the Cover Art Archive can change their services
  without notice. A changed service appears as an unreachable catalog, not as
  broken artwork.
