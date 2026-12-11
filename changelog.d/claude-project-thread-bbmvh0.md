### Security

- **The dashboard has a key.** Only a browser that holds it gets anything from `/api/` or `/files/`, so other programs and other accounts on this computer can't read your search or change it. The launchers and `pyrite open` give your browser the key the first time and it keeps it. For a phone or another device on `allowed_hosts`, `pyrite key` prints a link to open there once, and `pyrite key --new` replaces the key. See [The dashboard's key](docs/dashboard.md#the-dashboards-key).

- A link pasted into **Add a posting**, or a board or public data file, can no longer take the dashboard down with a small answer that unzips to gigabytes: every download is refused past its size limit, unzipped or not.
- A pasted link is now read only from the public address Pyrite checked, unless a proxy is set, which looks the name up itself. A site whose name answers a public address to the check and this computer to the connection is refused, as is a redirect to a private address.
- Another website can no longer make your browser start work on the dashboard or open its documents with a hidden image or link, when the dashboard is opened at 127.0.0.1 or localhost. The dashboard refuses any request the browser marks as coming from another site, including another port on this computer. Browsers don't mark requests to a plain-http address on your network, such as a name under `allowed_hosts`, so this doesn't cover those.
- The dashboard drops a connection that stalls partway through a request after 30 seconds, rather than holding it open for good.
- The page no longer needs inline styles allowed, so its Content Security Policy is strict for styles as well as scripts.
- A database error is no longer shown on the page with the query that failed. The details go to the dashboard's window, as other errors' do.
- A link to a PDF or other file in **Add a posting** is named as a file straight away, without downloading it first.
