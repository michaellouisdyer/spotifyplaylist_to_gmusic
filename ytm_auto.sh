#!/bin/bash
source /home/michael/ytm/ytm/bin/activate && cd /home/michael/ytm/spotifyplaylist_to_gmusic && python YouTube.py && echo $(date '+%d/%m/%Y %H:%M:%S') | tee -a log.txt
