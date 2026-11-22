import os

import pdfkit

from src.core.html_utils import markdown_to_safe_body

# wkhtmltopdf renders HTML with a WebKit engine: never let it run scripts or read
# local files / internal URLs referenced by (untrusted) report content.
PDF_OPTIONS = {
    "encoding": "UTF-8",
    "disable-javascript": None,
    "disable-local-file-access": None,
    "load-error-handling": "ignore",
    "load-media-error-handling": "ignore",
    "quiet": None,
}


class PDFGenerator:

    def generate_pdf(self, markdown_text: str, output_path: str) -> str:
        """
        Converts markdown text → sanitized HTML → PDF
        using pdfkit + wkhtmltopdf (Windows compatible).
        """

        html_body = markdown_to_safe_body(markdown_text)

        # Minimal professional template
        html = f"""
        <html>
        <head>
            <meta charset="utf-8">
            <style>
                body {{
                    font-family: Arial, sans-serif;
                    margin: 40px;
                    line-height: 1.6;
                }}
                h1, h2, h3 {{
                    color: #2c3e50;
                }}
                ul {{
                    margin-left: 20px;
                }}
            </style>
        </head>
        <body>
            {html_body}
        </body>
        </html>
        """

        # Ensure directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        # Convert HTML → PDF
        pdfkit.from_string(html, output_path, options=PDF_OPTIONS)

        return output_path
