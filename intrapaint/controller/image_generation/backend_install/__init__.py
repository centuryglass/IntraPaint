"""Installing the Stable Diffusion backends IntraPaint can generate with.

Modules here import no Qt, `Config` or `Cache`: their functions block, take everything they need as parameters, and
are run by the caller in an `AsyncTask`. `managed_comfyui` and `backend_launcher` are the exceptions: they run
processes and report on them with Qt signals on the main thread.
"""
