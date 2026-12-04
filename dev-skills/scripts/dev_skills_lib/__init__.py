"""Code that the dev-skills scripts share.

Python puts the folder of a script first on sys.path, so each script in dev-skills/scripts can import this package, also
in an installed copy of the plugin. The name is unique to the plugin, so that one process can load the scripts of two
plugins.
"""
