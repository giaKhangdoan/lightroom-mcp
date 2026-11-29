return {
    LrSdkVersion = 8.0,
    LrSdkMinimumVersion = 8.0,
    LrToolkitIdentifier = 'com.lrstyle.match',
    LrPluginName = 'Style Match',
    VERSION = { major = 0, minor = 5, revision = 15, build = 0 },
    -- Provider and shutdown hook may affect auto-start; if it still fails, test Modules versus Add.
    LrPluginInfoProvider = 'PluginInfoProvider.lua',
    LrInitPlugin = 'Init.lua',
    LrShutdownPlugin = 'Shutdown.lua',
    LrForceInitPlugin = true,
    LrLibraryMenuItems = { { title = 'Style Match: status', file = 'Status.lua' } },
}
