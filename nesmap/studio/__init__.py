"""NES Map Toolkit Studio -- the local browser application.

Studio is a Python service that serves its own front end and an API over
loopback. It imports NO GUI TOOLKIT: it has to start on a host with no Tk and
no display, which the Tkinter prototype cannot.

    server    the HTTP service, its security boundary and its routes
    static/   the front end -- HTML, CSS, JavaScript, Canvas, bundled locally

Every decision Studio makes is made in `nesmap.session`, which has no HTTP in
it; the API is a transport for those methods and nothing more. That split is
why the whole editing workflow can be tested without a browser, and why there
is one authoritative implementation of the engine's rules rather than two.
"""

__all__ = ["server"]
