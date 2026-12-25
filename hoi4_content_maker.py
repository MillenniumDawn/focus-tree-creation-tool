# =================================================================
#  Content Maker for Hearts of Iron 4
#  HOI4 Content Maker
#  Millennium Dawn Team
# =================================================================
#
#  COPYRIGHT NOTICE
#  Copyright (c) 2025 Millennium Dawn Team.
#
#  SPDX-License-Identifier: CC-BY-ND-4.0
#
#  Licensed under the Creative Commons Attribution-NoDerivatives
#  4.0 International License. See LICENSE in the repository root
#  for the complete terms.
#
#  CONTACT
#  For licensing enquiries, permissions, or general contact:
#    millenniumdawnteam@gmail.com
#
# =================================================================

"""
Content Maker for Hearts of Iron 4
HOI4 Content Maker  —  v2.0  |  Millennium Dawn Team

Copyright (c) 2025 Millennium Dawn Team.

Wiki    : https://hoi4.paradoxwikis.com/National_focus_modding
Requires: Python 3.14+  (tkinter built-in, no pip install needed)
Run     : python hoi4_content_maker.py

Starts the application from a clone without an install. The code is in
``src/hoi4cm/app.py``.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from hoi4cm.app import App, main  # noqa: E402

__all__ = ["App", "main"]

if __name__ == "__main__":
    main()
