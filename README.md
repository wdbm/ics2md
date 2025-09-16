# ics2md

This program converts an ICS calendar file to a Markdown summary. Specifically, it handles iCalendar line folding and text escaping, it extracts start, summary, URL and description information, it prints one heading per date `# YYYY-MM-DD` and one subheading per event `## YYYY-MM-DDTHHMMZ presentation: <summary>`, and adds bullet points for a URL and any speakers if the event description features them. There is no timezone conversaion. If the start time specifies `Z`, the `Z` is preserved.
