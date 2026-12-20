"""Versioned Manufacturing IR compiler. No implicit NX session access."""
def compile_ir(*args, **kwargs):
    # Keep schema/Rust extension dependencies out of the NX embedded process.
    from .compiler import compile_ir as compile_external
    return compile_external(*args, **kwargs)

__all__ = ['compile_ir']
