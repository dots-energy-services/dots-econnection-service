def calculate_cop(T_set : float, T_out : float) -> float:
    dT = T_set - T_out
    return 8.736555867367798 - 0.18997851 * dT + 0.00125921 * dT ** 2