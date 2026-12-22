"""Fault injection tests for the data track provenance gate (Step 5).

Design section 10.3 lists the data track failure scenarios that must be
covered: an evidence project using a simulated input, a simulated input with
a missing or tampered row marker, a mismatching audit plan hash or output
hash, an external simulated dataset without an audit, a quality chain that
loses the markers, a merged track and a report that references a result from
the other track.
"""
