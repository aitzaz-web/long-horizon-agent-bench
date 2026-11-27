if not get_option('no-binary')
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
        # No fused multiply-add: the filter must round exactly like Python
        c_args: cython_c_args + ['-ffp-contract=off'],
    )
endif
