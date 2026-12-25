import ast
from pathlib import Path
import re
import unittest

from streamlit.testing.v1 import AppTest


def app_styles():
    tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
    return next(node.value for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
                and '<style>' in node.value and 'stDownloadButton' in node.value)


def contrast(foreground, background):
    def luminance(hex_color):
        rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                  for v in rgb]
        return sum(v * weight for v, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
    values = sorted((luminance(foreground), luminance(background)))
    return (values[1] + 0.05) / (values[0] + 0.05)


class ExportStyleTests(unittest.TestCase):
    def rule(self, selector):
        return re.search(re.escape(selector) + r"\s*\{([^}]+)\}", app_styles()).group(1)

    def test_download_styles_are_global_and_override_theme(self):
        rule = self.rule('div[data-testid="stDownloadButton"] button')
        self.assertIn("background: #0f766e !important", rule)
        self.assertIn("color: #ffffff !important", rule)
        self.assertIn("min-height: 48px", rule)
        self.assertIn("width: 100%", rule)
        text = self.rule('div[data-testid="stDownloadButton"] button *')
        self.assertIn("color: inherit !important", text)
        self.assertIn("overflow-wrap: anywhere", text)

    def test_normal_hover_and_disabled_labels_have_aa_contrast(self):
        for foreground, background in [("#ffffff", "#0f766e"),
                                       ("#ffffff", "#115e59"),
                                       ("#cbd5e1", "#334155"),
                                       ("#cbd5e1", "#0f172a")]:
            self.assertGreaterEqual(contrast(foreground, background), 4.5)
        focus = self.rule('div[data-testid="stDownloadButton"] button:focus-visible')
        self.assertIn("outline: 3px solid #fbbf24", focus)
        disabled = self.rule('div[data-testid="stDownloadButton"] button:disabled')
        self.assertIn("opacity: 1", disabled)

    def test_downloads_render_inside_and_outside_expanders(self):
        source = 'import streamlit as st\nst.markdown(' + repr(app_styles()) + ', unsafe_allow_html=True)\n'
        source += '''
st.download_button("Download Model CSV", "a,b\\n1,2", "model.csv")
with st.expander("Exports", expanded=True):
    st.caption("All dates and releases | Unfiltered locked comparisons")
    st.download_button("Download Filtered Market CSV", "a,b\\n1,2", "market.csv")
    st.download_button("Download Matched Spreads CSV", "", "matched.csv", disabled=True)
'''
        app = AppTest.from_string(source).run()
        self.assertFalse(app.exception)
        buttons = app.get("download_button")
        self.assertEqual(len(buttons), 3)
        self.assertTrue(buttons[2].proto.disabled)


if __name__ == "__main__":
    unittest.main()
