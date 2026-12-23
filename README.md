# password-generator.py
Generates a random password of a specified length (default 12)
guarantees it includes at least one digit and one punctuation symbol, and 
wraps every digit in hyphens (stripping leading/trailing hyphens and collapsing 
consecutive ones) so the returned string may be longer than length

* Switched from random.choice() to secrets.choice() for cryptographically secure generation.
* Added a length < 2 check that raises a ValueError instead of looping infinitely.
* Removed - from symbols and chars (string.punctuation.replace("-", "")) so hyphens are strictly reserved as digit separators.
* Added argparse CLI flags: -l / --length (default 12), -c / --count (default 1), and --copy (uses pyperclip if installed, or macOS pbcopy).

# scraper-with_progress_bars.py
An async web scraper (AutoScraper) that scans one or more URLs using httpx for static HTML 
and falling back to headless Chromium via Playwright for JS-rendered pages—to find downloadable files across common extensions (documents, spreadsheets, images, archives, 
and media). It downloads them in batches of 10 with live rich progress bars and prints a summary table.
