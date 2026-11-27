if not get_option('no-binary')
    fast_c_args = cython_c_args + cc.get_supported_arguments([
        '-fno-math-errno',
        '-fno-trapping-math',
    ])
    py.extension_module(
        'recursions',
        'recursions.pyx',
        install: true,
        include_directories: [inc_np],
        subdir: 'arch/univariate',
        cython_args: cython_args,
        c_args: cython_c_args,
    )
    py.extension_module(
        '_msgarch',
        '_msgarch.pyx',
        install: true,
        include_directories: [inc_np],
        subdir: 'arch/univariate',
        cython_args: cython_args,
        c_args: fast_c_args,
    )
endif
