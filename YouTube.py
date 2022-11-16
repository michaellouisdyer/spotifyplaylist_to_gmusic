from ytmusicapi import YTMusic
from datetime import datetime
import os
import re
import argparse
from retrying import retry
import difflib
from collections import OrderedDict
from SpotifyExport import Spotify
from tqdm import tqdm
from tqdm.contrib.concurrent import process_map, thread_map
import settings

path = os.path.dirname(os.path.realpath(__file__)) + os.sep


class YTMusicTransfer:
    def __init__(self):
        self.api = YTMusic(settings['youtube']['headers'], settings['youtube']['user_id'])

    def create_playlist(self, name, info, privacy="PRIVATE", tracks=None):
        return self.api.create_playlist(name, info, privacy, video_ids=tracks)

    def get_best_fit_song_id(self, results, song):
        match_score = {}
        title_score = {}
        for res in results:
            if res['resultType'] not in ['song', 'video']:
                continue

            try:
                durationItems = res['duration'].split(':')
            except AttributeError as e:
                print(e)
                return None
            if type(durationItems[0]) == str:
                duration = 180
            else:
                duration = int(durationItems[0]) * 60 + int(durationItems[1])
            durationMatch = 1 - abs(duration - song['duration']) * 2 / song['duration']

            title = res['title']
            # for videos,
            # if res['resultType'] == 'video':
            titleSplit = title.split('-')
            if len(titleSplit) == 2:
                title = titleSplit[1]
            artists = res.get('artist')
            if not artists:
                artists = ' '.join([a['name'] for a in res['artists']])

            title_score[res['videoId']] = difflib.SequenceMatcher(a=title.lower(), b=song['name'].lower()).ratio()
            scores = [durationMatch * 5, title_score[res['videoId']],
                      difflib.SequenceMatcher(a=artists.lower(), b=song['artist'].lower()).ratio()]

            #add album for songs only
            if res['resultType'] == 'song' and res['album'] is not None:
                scores.append(difflib.SequenceMatcher(a=res['album']['name'].lower(), b=song['album'].lower()).ratio())

            match_score[res['videoId']] = sum(scores) / (len(scores) + 1) * max(1, int(res['resultType'] == 'song') * 1.5)

        if len(match_score) == 0:
            return None

        #don't return songs with titles <45% match
        max_score = max(match_score, key=match_score.get)
        return max_score
    def search_song(self, song):
        query = song['artist'] + ' ' + song['name']
        query = query.replace(" &", "")
        try:
            result = self.api.search(query)
        except IndexError as e:
            print(e)
            print("Issue with current version of ytm")
            result = ""

        if len(result) == 0:
            print("could not find " + query)
            return None
        else:
            try:
                targetSong = self.get_best_fit_song_id(result, song)
                return targetSong
            except Exception as e:
                print("error getting song fit")
                print(e)
                return None


    def search_songs(self, tracks, parallel=True):
        if parallel:
            video_ids = thread_map(self.search_song, list(tracks))
        else:
            video_ids = [self.search_song(x) for x in list(tracks)]
        video_ids = [x for x in video_ids if x is not None]
        return video_ids

    def add_playlist_items(self, playlistId, videoIds):
        videoIds = OrderedDict.fromkeys(videoIds)
        self.api.add_playlist_items(playlistId, videoIds)

    def get_playlist_id(self, name):
        pl = self.api.get_library_playlists(10000)
        try:
            playlist = next(x for x in pl if x['title'].find(name) != -1)['playlistId']
            return playlist
        except:
            raise Exception("Playlist title not found in playlists")

    def remove_songs(self, playlistId):
        items = self.api.get_playlist(playlistId, 10000)['tracks']
        if len(items) > 0:
            self.api.remove_playlist_items(playlistId, items)

    def remove_playlists(self, pattern, force=False):
        playlists = self.api.get_library_playlists(10000)
        p = re.compile("{0}".format(pattern))
        matches = [pl for pl in playlists if p.match(pl['title'])]
        if force:
            print("\n".join([pl['title'] for pl in matches]))
            [self.api.delete_playlist(pl['playlistId']) for pl in matches]
            print(str(len(matches)) + " playlists deleted.")
            return
        print("The following playlists will be removed:")
        print("\n".join([pl['title'] for pl in matches]))
        print("Please confirm (y/n):")

        choice = input().lower()
        if choice[:1] == 'y':
            [self.api.delete_playlist(pl['playlistId']) for pl in matches]
            print(str(len(matches)) + " playlists deleted.")
        else:
            print("Aborted. No playlists were deleted.")


def get_args():
    parser = argparse.ArgumentParser(description='Transfer spotify playlist to YouTube Music.')
    parser.add_argument("playlist", type=str, help="Provide a playlist Spotify link. Alternatively, provide a text file (one song per line)")
    parser.add_argument("-u", "--update", type=str, help="Delete all entries in the provided Google Play Music playlist and update the playlist with entries from the Spotify playlist.")
    parser.add_argument("-n", "--name", type=str, help="Provide a name for the YouTube Music playlist. Default: Spotify playlist name")
    parser.add_argument("-i", "--info", type=str, help="Provide description information for the YouTube Music Playlist. Default: Spotify playlist description")
    parser.add_argument("-d", "--date", action='store_true', help="Append the current date to the playlist name")
    parser.add_argument("-p", "--public", action='store_true', help="Make the playlist public. Default: private")
    parser.add_argument("-r", "--remove", action='store_true', help="Remove playlists with specified regex pattern.")
    parser.add_argument("-a", "--all", action='store_true', help="Transfer all public playlists of the specified user (Spotify User ID).")
    return parser.parse_args()


# @retry(wait_exponential_multiplier=1000, wait_exponential_max=10000)
def find_and_delete(ytmusic, gpm_playlist_name, playlist):
    try:    
        playlistId = ytmusic.get_playlist_id(gpm_playlist_name)
        ytmusic.remove_playlists(gpm_playlist_name, force=True)
    except Exception as e:
        print(e)
        print("Continuing...")
    print(f"Found playlist {gpm_playlist_name}")


    print(f"Creating {gpm_playlist_name}")
    playlistId = ytmusic.create_playlist(gpm_playlist_name, playlist["description"], 'PRIVATE')
    return playlistId

def update_one(spotify_link, gpm_playlist_name):
    ytmusic = YTMusicTransfer()
    try:
        playlist = Spotify().getSpotifyPlaylist(spotify_link)
    except Exception as ex:
        print("Could not get Spotify playlist. Please check the playlist link.\n Error: " + repr(ex))
        return

    date = " " + datetime.today().strftime('%m/%d/%Y')
    playlist["description"] += f" | Updated : {date}"

    try:
        playlist_id = find_and_delete( ytmusic, gpm_playlist_name, playlist)
        videoIds = ytmusic.search_songs(playlist['tracks'])
        ytmusic.add_playlist_items(playlist_id, videoIds)
        # ytmusic.remove_songs(playlistId)
    except Exception as e:
        print(e)

def multiple():
    playlists = {
    # "https://open.spotify.com/playlist/1Fw5yDDj2XWTPawopGsPf6" : "HS Reunion",
    "https://open.spotify.com/playlist/37i9dQZF1DX4dyzvuaRJ0n" : "mint Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DX5kjCvsC5isB" : "Fierce Femmes Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DXaWgNWdGsjlE" : "Sludge Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DX2L0iB23Enbq" : "TikTok Hits Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DWSJHnPb1f0X3": "Cardio Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DX4JAvHpjipBk": "New Music Friday Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DX8AliSIsGeKd" : "Electronic Rising Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DWYs83FtTMQFw" : "Hot Rhythmic Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DX4WYpdgoIcn6" : "Chill Hits Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M" : "Todays Top Hits Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DX97SIuADeA1Y" : "Slap Spotify",
    "https://open.spotify.com/playlist/4Mq1gHg3rjwjHt46cbjR67" : "Car Vybes",
    "https://open.spotify.com/playlist/37i9dQZF1DX2L0iB23Enbq" : "Viral Hits Spotify",
    "https://open.spotify.com/playlist/37i9dQZF1DWXhcuQw7KIeM": "Northern Spirits",
    "https://open.spotify.com/playlist/1eAogmcU3ahhhUpWUwPzF3?si=e1b631d5d2174c86":"Guns"
    # "https://open.spotify.com/playlist/7bd0Rj9wpTo1d218WFLWKD" : "That Emo Life",
    # "https://open.spotify.com/playlist/1qsvq3x0bPOfpYobipClVu" : "Mikael",
     }
    for spotify_link, gpm_playlist_name in tqdm(playlists.items()):
        tqdm.write("Playlist: " + gpm_playlist_name)
        update_one(spotify_link, gpm_playlist_name)

        tqdm.write("Finished " + gpm_playlist_name)

def delete_playlists():
    playlists = [
        "mint"
    ]
    for gpm_playlist_name in tqdm(playlists):
        tqdm.write("Playlist: " + gpm_playlist_name)
        ytmusic = YTMusicTransfer()
        ytmusic.remove_playlists(gpm_playlist_name)
        tqdm.write("Finished " + gpm_playlist_name)

def main():
    # delete_playlists()
    multiple()

def one():
    args = get_args()
    ytmusic = YTMusicTransfer()

    if args.all:
        s = Spotify()
        pl = s.getUserPlaylists(args.playlist)
        print(str(len(pl)) + " playlists found. Starting transfer...")
        count = 1
        for p in pl:
            print("Playlist " + str(count) + ": " + p['name'])
            count = count + 1
            try:
                playlist = Spotify().getSpotifyPlaylist(p['external_urls']['spotify'])
                videoIds = ytmusic.search_songs(playlist['tracks'])
                playlist_id = ytmusic.create_playlist(p['name'], p['description'],
                                                    'PUBLIC' if args.public else 'PRIVATE',
                                                    videoIds)
                print(playlist_id)
            except Exception as ex:
                print("Could not transfer playlist " + p['name'] + ". Exception" + str(ex))
        return

    if args.remove:
        ytmusic.remove_playlists(args.playlist)
        return

    date = ""
    if args.date:
        date = " " + datetime.today().strftime('%m/%d/%Y')
    try:
        playlist = Spotify().getSpotifyPlaylist(args.playlist)
    except Exception as ex:
        print("Could not get Spotify playlist. Please check the playlist link.\n Error: " + repr(ex))
        return

    date = " " + datetime.today().strftime('%m/%d/%Y')
    name = args.name + date if args.name else playlist['name'] + date
    info = playlist['description'] if (args.info is None) else args.info
    info += f"Updated : {date}"


    if args.update:
        playlistId = ytmusic.get_playlist_id(args.update)
        videoIds = ytmusic.search_songs(playlist['tracks'])
        ytmusic.remove_songs(playlistId)
        ytmusic.add_playlist_items(playlistId, videoIds)

    else:
        videoIds = ytmusic.search_songs(playlist['tracks'])
        playlistId = ytmusic.create_playlist(name, info, 'PUBLIC' if args.public else 'PRIVATE')
        ytmusic.add_playlist_items(playlistId, videoIds)

        print("Success: created playlist \"" + name + "\"\n" +
              "https://music.youtube.com/playlist?list=" + playlistId)


if __name__ == "__main__":
    main()
