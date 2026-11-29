def classFactory(iface):
    from .plugin import CommandLinePlugin

    return CommandLinePlugin(iface)
