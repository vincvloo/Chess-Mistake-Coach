"""Entry point of the installed Windows program, Chess Mistake Coach.exe.

Same as the desktop shortcut of a project-folder install
(`pythonw -m chess_mistake_coach serve`): starts the app, or opens a window
onto it if it's already running. Built with PyInstaller by build.ps1.
"""

import multiprocessing
import sys

if __name__ == "__main__":
    # Large backlogs are analysed by several worker processes
    # (analysis_runner). In a packaged program each worker is this same .exe
    # started again; freeze_support() makes it run the worker and exit
    # instead of starting a second copy of the app.
    multiprocessing.freeze_support()

    from chess_mistake_coach.web.serve_cli import serve_main
    serve_main(sys.argv[1:])
