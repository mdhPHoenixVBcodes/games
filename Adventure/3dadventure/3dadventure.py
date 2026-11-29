import os
from importlib import import_module
from pathlib import Path

from ursina import Entity, camera, color, destroy, invoke
from ursina.texture import Texture

player_name = input('Enter your username: ').strip() or 'Player'
os.environ['GAME_USERNAME'] = player_name

from adventure_state import app

APP_DIR = Path(__file__).resolve().parent
FADE_DURATION = 0.75


def create_loading_image(filename):
    texture = Texture(APP_DIR / filename)
    image_aspect = texture.width / texture.height
    screen_aspect = camera.aspect_ratio
    if image_aspect > screen_aspect:
        image_scale = (screen_aspect, screen_aspect / image_aspect)
    else:
        image_scale = (image_aspect, 1)

    image = Entity(
        parent=camera.ui,
        model='quad',
        texture=texture,
        scale=image_scale,
        color=color.rgba(1, 1, 1, 0),
        transparency=True,
    )
    image.animate_color(color.white, duration=FADE_DURATION)
    return image


def fade_out_loading_image(image):
    image.animate_color(color.rgba(1, 1, 1, 0), duration=FADE_DURATION)
    destroy(image, delay=FADE_DURATION)


def show_loading_sequence():
    first_image = create_loading_image('loading1.png')

    def show_second_image():
        second_image = create_loading_image('loading2.png')
        fade_out_loading_image(first_image)

        def load_game():
            import_module('adventure_game')
            fade_out_loading_image(second_image)

        invoke(load_game, delay=3)

    invoke(show_second_image, delay=3)


show_loading_sequence()
app.run()
