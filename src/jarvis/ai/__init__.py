"""ai providers: a small interface, and the local ollama implementation.

nothing here imports the ui. providers are synchronous and meant to run on a worker thread;
cancel a running reply with a CancelToken.
"""
