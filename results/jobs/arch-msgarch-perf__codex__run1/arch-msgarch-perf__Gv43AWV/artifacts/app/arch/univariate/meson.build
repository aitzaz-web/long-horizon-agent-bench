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
        '_ms_recursions',
        '_ms_recursions.pyx',
        install: true,
        subdir: 'arch/univariate',
        cython_args: cython_args,
        # Match Python's separate multiplication and addition in the filter.
        c_args: cc.get_supported_arguments('-ffp-contract=off'),
    )
endif
