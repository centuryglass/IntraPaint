"""Installing the Stable Diffusion backends IntraPaint can generate with.

Modules here import no Qt, `Config` or `Cache`: their functions block, take everything they need as parameters, and
are run by the caller in an `AsyncTask`. `managed_comfyui` is the exception: it hands a running process's callbacks
to the main thread as Qt signals.
"""
