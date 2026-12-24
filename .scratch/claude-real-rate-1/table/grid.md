# Grid study before (master 05ac647b) and after (0f83b796)

```text
## eh_microgrid {'before': ('completed', '', 56), 'after': ('completed', '', 57)}
   before_measures {'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'pass', 'transformer_loading': 'pass'}
   bought same
## eh_datacenter {'before': ('completed', '', 36), 'after': ('completed', '', 36)}
   before_measures {'campus_voltage': 'not_rechecked', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'not_rechecked', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'pass', 'transformer_loading': 'pass'}
   bought same
## eh_h2_hub {'before': ('completed', '', 62), 'after': ('completed', '', 56)}
   before_measures {'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   bought 
     B [(None, 'chosen', None, 3608000.0), (None, 'chosen', None, 3092400.0)]
     A [(None, 'chosen', None, 3608000.0), (None, 'chosen', None, 3436000.0)]
## eh_ipp_hybrid {'before': ('completed', '', 11), 'after': ('completed', '', 19)}
   before_measures {'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated'}
   with_measures {'cable_loading': 'fail', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'pass'}
   bought same
## eh_microgrid_staged {'before': ('completed', '', 203), 'after': ('completed', '', 187)}
   before_measures {'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'pass', 'transformer_loading': 'pass'}
   bought same
## eh_datacenter_staged {'before': ('completed', '', 110), 'after': ('completed', '', 126)}
   before_measures {'campus_voltage': 'not_rechecked', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'not_rechecked', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'pass', 'transformer_loading': 'pass'}
   bought same
## eh_h2_hub_staged {'before': ('completed', '', 149), 'after': ('completed', '', 168)}
   before_measures {'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   bought same
## eh_ammonia_staged {'before': ('completed', '', 34), 'after': ('completed', '', 34)}
   before_measures {'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   bought 
     B [(None, 'chosen', None, 3608000.0), (None, 'chosen', None, 3092400.0)]
     A [(None, 'chosen', None, 3608000.0), (None, 'chosen', None, 3436000.0)]
## eh_concentrator_staged {'before': ('completed', '', 35), 'after': ('completed', '', 42)}
   before_measures {'campus_voltage': 'not_rechecked', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'not_rechecked', 'switchgear': 'not_rated', 'transformer_loading': 'pass'}
   with_measures {'cable_loading': 'pass', 'campus_voltage': 'pass', 'pcc_power_factor': 'unknown', 'pcc_q_band': 'unknown', 'pcc_reactive': 'pass', 'pcc_voltage': 'pass', 'switchgear': 'pass', 'transformer_loading': 'pass'}
   bought 
     B [(None, 'chosen', None, 687200.0), (None, 'chosen', None, 828000.0)]
     A [(None, 'chosen', None, 687200.0), (None, 'chosen', None, 897000.0)]
```
