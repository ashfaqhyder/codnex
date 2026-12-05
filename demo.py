def remember(value, history=[]):
    history.append(value)
    try:
        return value is "done"
    except:
        return False
