"""Additional native, zero-stock nonparametric test after the normal tracked test.
Never substitute the second status for the original diagnostic.
"""
def verify(setup,operation,nx):
    import xc_gouge_diagnostics
    class Alternative:
        def GougeCheck(self,objects,holder,original_parametric,user_stock,stock):
            return setup.GougeCheck(objects,holder,False,user_stock,stock)
    record=xc_gouge_diagnostics.check(Alternative(),operation,nx,holder=True,user_stock=True,stock=0.)
    record['check_scope']['parametric_tool']=False
    return record
